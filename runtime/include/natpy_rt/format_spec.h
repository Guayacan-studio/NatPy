#pragma once

// Python's format-spec mini-language, shared by format(), str.format() and f-string
// specs (strings.md §8). Errors mirror CPython's ValueError/TypeError messages.
//
// An f-string lowers to its pieces concatenated, each field through these helpers.

#include <charconv>
#include <cstdio>
#include <initializer_list>
#include <string_view>
#include <functional>
#include <vector>
#include <cmath>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <type_traits>

#include "exceptions.h"
#include "object.h"
#include "repr.h"
#include "string.h"

namespace NatPy {
namespace rt {

// An f-string's pieces, joined: one allocation, and a braced list evaluates them left to right.
inline std::string natpy_str_concat(std::initializer_list<std::string_view> parts) {
    size_t size = 0;
    for (std::string_view p : parts) size += p.size();
    std::string out;
    out.reserve(size);
    for (std::string_view p : parts) out.append(p);
    return out;
}

// Names stdlib-layer classes through a template parameter, so only a TU that
// actually instantiates the caller (generated code, which includes builtins) needs them complete.
template <typename D>
struct natpy_format_dependent_str {
    using type = NatPy::builtins::str;
};

// The pieces of an f-string or of a sum of strings as one `str`. `D` only makes its class a dependent name.
template <typename D = void>
Ref<typename natpy_format_dependent_str<D>::type> natpy_concat(std::initializer_list<std::string_view> parts) {
    return natpy_make_ref<typename natpy_format_dependent_str<D>::type>(natpy_str_concat(parts));
}

struct NatpyFormatSpec {
    std::string fill = " ";  // one UTF-8 codepoint
    char align = 0;          // '<' '>' '^' '=' or 0 (type default)
    char sign = 0;           // '+' '-' ' ' or 0
    bool coerce_neg_zero = false;
    bool alternate = false;
    bool fill_specified = false;
    int64_t width = -1;
    char grouping = 0;  // ',' '_' or 0
    int64_t precision = -1;
    char frac_grouping = 0;  // ',' '_' or 0: Python 3.14's fractional-part separator
    char type = 0;
    int group = 0;  // digits between two separators, 0 for none
};

[[noreturn]] inline void natpy_format_value_error(const std::string& msg) {
    natpy_raise(natpy_make_ref<ValueError>(msg));
}

[[noreturn]] inline void natpy_format_type_error(const std::string& msg) {
    natpy_raise(natpy_make_ref<TypeError>(msg));
}

// Raises the stdlib-layer `builtins.OverflowError`, which this header can't name: `builtins` defines it
// (emit_runtime_owner.cpp).
[[noreturn]] NATPY_RT_API void natpy_throw_overflow_error(const std::string& msg);

// `int(x)` of a native `cython.*` integer: an unsigned value past `int64_t`'s range raises
// OverflowError rather than wrapping, since NatPy's `int` is 64-bit (primitives.md §4.1).
template <typename T>
int64_t natpy_int_from_native(T v) {
    if constexpr (std::is_unsigned_v<T> && sizeof(T) >= sizeof(int64_t)) {
        if (v > static_cast<T>(INT64_MAX)) natpy_throw_overflow_error("int too large to convert to int64");
    }
    return static_cast<int64_t>(v);
}

inline bool natpy_is_format_align(char c) { return c == '<' || c == '>' || c == '=' || c == '^'; }

// A presentation type as an error message shows it.
inline std::string natpy_format_code_text(char code) {
    if (code > ' ' && code <= '~') return std::string(1, code);
    char hex[8];
    std::snprintf(hex, sizeof(hex), "\\x%x", static_cast<unsigned>(static_cast<unsigned char>(code)));
    return hex;
}

[[noreturn]] inline void natpy_format_unknown_code(char code, std::string_view type_name) {
    natpy_format_value_error("Unknown format code '" + natpy_format_code_text(code) + "' for object of type '" +
                             std::string(type_name) + "'");
}

// Group size for the spec's separator (PEP 378/515), or ValueError for an incompatible type.
inline int natpy_format_group_size(const NatpyFormatSpec& f, char effective_type) {
    if (f.grouping == 0) return 0;
    if (std::string_view("defgEG%F").find(effective_type) != std::string_view::npos) return 3;
    if (f.grouping == '_' && std::string_view("boxX").find(effective_type) != std::string_view::npos) return 4;
    natpy_format_value_error(std::string("Cannot specify '") + f.grouping + "' with '" +
                             natpy_format_code_text(effective_type) + "'.");
}

// `default_align`: '>' for numbers, '<' for strings (a bare `0` flag implies '=' only for '>').
inline NatpyFormatSpec natpy_parse_format_spec(std::string_view spec, char default_align,
                                               std::string_view type_name) {
    NatpyFormatSpec f;
    size_t pos = 0;
    const size_t end = spec.size();
    size_t first_len = end == 0 ? 0 : utf8_codepoint_length(static_cast<unsigned char>(spec[0]));
    bool align_specified = false;
    if (first_len < end && natpy_is_format_align(spec[first_len])) {
        f.fill = std::string(spec.substr(0, first_len));
        f.fill_specified = true;
        f.align = spec[first_len];
        align_specified = true;
        pos = first_len + 1;
    } else if (end > 0 && natpy_is_format_align(spec[0])) {
        f.align = spec[0];
        align_specified = true;
        pos = 1;
    }
    if (pos < end && (spec[pos] == '+' || spec[pos] == '-' || spec[pos] == ' ')) f.sign = spec[pos++];
    if (pos < end && spec[pos] == 'z') {
        f.coerce_neg_zero = true;
        ++pos;
    }
    if (pos < end && spec[pos] == '#') {
        f.alternate = true;
        ++pos;
    }
    if (!f.fill_specified && pos < end && spec[pos] == '0') {
        f.fill = "0";
        f.fill_specified = true;
        if (!align_specified && default_align == '>') f.align = '=';
        ++pos;
    }
    auto parse_int = [&](int64_t& out) {
        size_t start = pos;
        int64_t v = 0;
        while (pos < end && spec[pos] >= '0' && spec[pos] <= '9') {
            if (v > (INT64_MAX - 9) / 10) natpy_format_value_error("Too many decimal digits in format string");
            v = v * 10 + (spec[pos] - '0');
            ++pos;
        }
        if (pos != start) out = v;
        return pos != start;
    };
    parse_int(f.width);
    if (pos < end && spec[pos] == ',') {
        f.grouping = ',';
        ++pos;
    }
    if (pos < end && spec[pos] == '_') {
        if (f.grouping != 0) natpy_format_value_error("Cannot specify both ',' and '_'.");
        f.grouping = '_';
        ++pos;
    }
    if (pos < end && spec[pos] == ',' && f.grouping == '_') natpy_format_value_error("Cannot specify both ',' and '_'.");
    if (pos < end && spec[pos] == '.') {
        ++pos;
        bool has_precision = parse_int(f.precision);
        if (pos < end && (spec[pos] == ',' || spec[pos] == '_')) {
            f.frac_grouping = spec[pos++];
            if (pos < end && spec[pos] == (f.frac_grouping == ',' ? '_' : ',')) {
                natpy_format_value_error("Cannot specify both ',' and '_'.");
            }
        } else if (!has_precision) {
            natpy_format_value_error("Format specifier missing precision");
        }
    }
    if (end - pos > 1) {
        natpy_format_value_error("Invalid format specifier '" + std::string(spec) + "' for object of type '" +
                                 std::string(type_name) + "'");
    }
    if (pos < end) f.type = spec[pos];
    f.group = natpy_format_group_size(f, f.type != 0 ? f.type : default_align == '>' ? 'd' : 's');
    return f;
}

inline std::string natpy_format_repeat_fill(const std::string& fill, int64_t n) {
    std::string out;
    out.reserve(fill.size() * static_cast<size_t>(n));
    for (int64_t i = 0; i < n; ++i) out += fill;
    return out;
}

// Pads `body` (already `len` codepoints) out to the spec's width.
inline std::string natpy_format_align(std::string body, int64_t len, const NatpyFormatSpec& f, char align) {
    if (f.width <= len) return body;
    int64_t pad = f.width - len;
    if (align == '>') return natpy_format_repeat_fill(f.fill, pad) + body;
    if (align == '^') {
        int64_t left = pad / 2;
        return natpy_format_repeat_fill(f.fill, left) + body + natpy_format_repeat_fill(f.fill, pad - left);
    }
    return body + natpy_format_repeat_fill(f.fill, pad);
}

// Groups digits from the right; zero-pads (grouped too) up to `min_width` for `0`-fill + '='.
inline std::string natpy_format_group_digits(std::string digits, int group, char sep, int64_t min_width) {
    if (group == 0) {
        if (static_cast<int64_t>(digits.size()) < min_width)
            digits.insert(0, static_cast<size_t>(min_width - static_cast<int64_t>(digits.size())), '0');
        return digits;
    }
    auto grouped = [&](const std::string& d) {
        std::string out;
        size_t n = d.size();
        for (size_t i = 0; i < n; ++i) {
            if (i != 0 && (n - i) % static_cast<size_t>(group) == 0) out += sep;
            out += d[i];
        }
        return out;
    };
    std::string out = grouped(digits);
    while (static_cast<int64_t>(out.size()) < min_width) {
        digits.insert(0, 1, '0');
        out = grouped(digits);
    }
    return out;
}

// sign + prefix + integer digits (grouped) + rest ('.frac', 'e+NN', '%').
inline std::string natpy_format_number(const std::string& sign, const std::string& prefix, std::string digits,
                                       const std::string& rest, const NatpyFormatSpec& f) {
    char align = f.align == 0 ? '>' : f.align;
    int64_t fixed = static_cast<int64_t>(sign.size() + prefix.size() + utf8_codepoint_count(rest));
    const bool number = !digits.empty();  // 'inf', 'nan' and a character are all `rest`
    int64_t min_width = (number && f.fill == "0" && align == '=' && f.width > fixed) ? f.width - fixed : 0;
    std::string body_digits = natpy_format_group_digits(std::move(digits), f.group, f.grouping, min_width);
    int64_t len = fixed + static_cast<int64_t>(utf8_codepoint_count(body_digits));
    if (align == '=') {
        std::string pad = f.width > len ? natpy_format_repeat_fill(f.fill, f.width - len) : std::string();
        return sign + prefix + pad + body_digits + rest;
    }
    return natpy_format_align(sign + prefix + body_digits + rest, len, f, align);
}

inline std::string natpy_format_sign(bool negative, char sign) {
    if (negative) return "-";
    if (sign == '+') return "+";
    if (sign == ' ') return " ";
    return "";
}

// ---- float -------------------------------------------------------------

inline std::string natpy_float_to_chars(double v, std::chars_format fmt, int precision) {
    std::string buf(static_cast<size_t>(precision) + 400, '\0');
    auto res = std::to_chars(buf.data(), buf.data() + buf.size(), v, fmt, precision);
    buf.resize(static_cast<size_t>(res.ptr - buf.data()));
    return buf;
}

inline void natpy_strip_trailing_fraction_zeros(std::string& mantissa) {
    size_t dot = mantissa.find('.');
    if (dot == std::string::npos) return;
    while (mantissa.back() == '0') mantissa.pop_back();
    if (mantissa.back() == '.') mantissa.pop_back();
}

// %g-style, finite non-negative `v`; fixed notation iff -4 <= exponent < exp_threshold.
inline std::string natpy_float_general(double v, int precision, int exp_threshold, bool alternate, bool upper) {
    int p = precision == 0 ? 1 : precision;
    std::string sci = natpy_float_to_chars(v, std::chars_format::scientific, p - 1);
    size_t e = sci.find('e');
    int exp10 = std::stoi(sci.substr(e + 1));
    std::string out;
    if (exp10 >= -4 && exp10 < exp_threshold) {
        out = natpy_float_to_chars(v, std::chars_format::fixed, p - 1 - exp10);
        if (!alternate) natpy_strip_trailing_fraction_zeros(out);
    } else {
        std::string mantissa = sci.substr(0, e);
        if (!alternate) natpy_strip_trailing_fraction_zeros(mantissa);
        out = mantissa + natpy_float_exponent_text(exp10, upper);
    }
    return out;
}

// `single`: `value` is a widened `float` (`cython.float`), whose shortest repr is the float's own.
inline std::string natpy_format_float(double value, std::string_view spec, std::string_view type_name = "float",
                                      bool single = false) {
    NatpyFormatSpec f = natpy_parse_format_spec(spec, '>', type_name);
    char type = f.type;
    switch (type) {
        case 0: case 'e': case 'E': case 'f': case 'F': case 'g': case 'G': case 'n': case '%':
            break;
        default:
            natpy_format_unknown_code(type, type_name);
    }
    bool upper = type == 'E' || type == 'F' || type == 'G';
    bool percent = type == '%';
    double v = percent ? value * 100.0 : value;
    bool negative = std::signbit(v) && !std::isnan(v);
    double a = std::fabs(v);
    std::string text;
    if (std::isnan(v) || std::isinf(v)) {
        text = std::isnan(v) ? (upper ? "NAN" : "nan") : (upper ? "INF" : "inf");
    } else {
        int precision = f.precision < 0 ? 6 : static_cast<int>(f.precision);
        switch (type) {
            case 0:
                if (f.precision < 0) {
                    text = single ? natpy_float_repr_abs(static_cast<float>(a)) : natpy_float_repr_abs(a);
                } else {
                    text = natpy_float_general(a, precision, precision == 0 ? 0 : precision - 1, f.alternate, false);
                    if (!f.alternate && text.find_first_of(".e") == std::string::npos) text += ".0";
                }
                break;
            case 'e': case 'E': {
                text = natpy_float_to_chars(a, std::chars_format::scientific, precision);
                size_t e = text.find('e');
                text = text.substr(0, e) + natpy_float_exponent_text(std::stoi(text.substr(e + 1)), upper);
                break;
            }
            case 'f': case 'F': case '%':
                text = natpy_float_to_chars(a, std::chars_format::fixed, precision);
                break;
            default:  // 'g' 'G' 'n'
                text = natpy_float_general(a, precision, precision == 0 ? 1 : precision, f.alternate, upper);
                break;
        }
        if (f.alternate && text.find('.') == std::string::npos) text.insert(std::min(text.find_first_of("eE"), text.size()), ".");
        if (negative && f.coerce_neg_zero && text.find_first_of("123456789") == std::string::npos) negative = false;
    }
    if (f.frac_grouping != 0) {
        size_t dot = text.find('.');
        if (dot != std::string::npos) {
            size_t frac_end = text.find_first_not_of("0123456789", dot + 1);
            if (frac_end == std::string::npos) frac_end = text.size();
            std::string grouped;
            for (size_t i = dot + 1; i < frac_end; ++i) {
                if (i != dot + 1 && (i - dot - 1) % 3 == 0) grouped += f.frac_grouping;
                grouped += text[i];
            }
            text = text.substr(0, dot + 1) + grouped + text.substr(frac_end);
        }
    }
    if (percent) text += '%';
    size_t int_end = text.find_first_not_of("0123456789");
    if (int_end == std::string::npos) int_end = text.size();
    std::string digits = text.substr(0, int_end);
    std::string rest = text.substr(int_end);
    return natpy_format_number(natpy_format_sign(negative, f.sign), "", std::move(digits), rest, f);
}

// ---- int ---------------------------------------------------------------

// An integer given as a sign and a magnitude, so every int64_t and uint64_t value formats exactly.
template <typename D = void>
std::string natpy_format_int_parts(bool negative, uint64_t mag, std::string_view spec, std::string_view type_name) {
    NatpyFormatSpec f = natpy_parse_format_spec(spec, '>', type_name);
    char type = f.type;
    switch (type) {
        case 'e': case 'E': case 'f': case 'F': case 'g': case 'G': case '%':
            return natpy_format_float(negative ? -static_cast<double>(mag) : static_cast<double>(mag), spec, type_name);
        case 0: case 'd': case 'n': case 'b': case 'o': case 'x': case 'X': case 'c':
            break;
        default:
            natpy_format_unknown_code(type, type_name);
    }
    if (f.precision >= 0) natpy_format_value_error("Precision not allowed in integer format specifier");
    if (f.coerce_neg_zero) natpy_format_value_error("Negative zero coercion (z) not allowed in integer format specifier");
    if (type == 'c') {
        if (f.sign != 0) natpy_format_value_error("Sign not allowed with integer format specifier 'c'");
        if (f.alternate) natpy_format_value_error("Alternate form (#) not allowed with integer format specifier 'c'");
        if (negative || mag > 0x10FFFF) natpy_throw_overflow_error("%c arg not in range(0x110000)");
        std::string ch = utf8_encode_codepoint(static_cast<uint32_t>(mag));
        return natpy_format_number("", "", "", ch, f);
    }
    int base = 10;
    std::string prefix;
    if (type == 'b') { base = 2; prefix = "0b"; }
    else if (type == 'o') { base = 8; prefix = "0o"; }
    else if (type == 'x') { base = 16; prefix = "0x"; }
    else if (type == 'X') { base = 16; prefix = "0X"; }
    if (!f.alternate) prefix.clear();
    char buf[80];
    auto res = std::to_chars(buf, buf + sizeof(buf), mag, base);
    std::string digits(buf, res.ptr);
    if (type == 'X') {
        for (char& c : digits) {
            if (c >= 'a') c = static_cast<char>(c - 'a' + 'A');
        }
    }
    return natpy_format_number(natpy_format_sign(negative, f.sign), prefix, std::move(digits), "", f);
}

template <typename D = void>
std::string natpy_format_int(int64_t value, std::string_view spec, std::string_view type_name = "int") {
    const bool negative = value < 0;
    const uint64_t mag = negative ? static_cast<uint64_t>(0) - static_cast<uint64_t>(value) : static_cast<uint64_t>(value);
    return natpy_format_int_parts<D>(negative, mag, spec, type_name);
}

// bool is an int subclass: an empty spec gives str(), anything else the int form.
template <typename D = void>
std::string natpy_format_bool(bool value, std::string_view spec) {
    if (spec.empty()) return value ? "True" : "False";
    return natpy_format_int<D>(value ? 1 : 0, spec, "bool");
}

// ---- str ---------------------------------------------------------------

inline std::string natpy_format_str(std::string_view s, std::string_view spec) {
    if (spec.empty()) return std::string(s);
    NatpyFormatSpec f = natpy_parse_format_spec(spec, '<', "str");
    char type = f.type == 0 ? 's' : f.type;
    if (type != 's') {
        natpy_format_unknown_code(type, "str");
    }
    if (f.sign != 0) {
        natpy_format_value_error(std::string(f.sign == ' ' ? "Space" : "Sign") + " not allowed in string format specifier");
    }
    if (f.coerce_neg_zero) natpy_format_value_error("Negative zero coercion (z) not allowed in string format specifier");
    if (f.alternate) natpy_format_value_error("Alternate form (#) not allowed in string format specifier");
    if (f.align == '=') natpy_format_value_error("'=' alignment not allowed in string format specifier");
    std::string body;
    int64_t len;
    if (f.precision >= 0 && static_cast<int64_t>(utf8_codepoint_count(s)) > f.precision) {
        body = std::string(s.substr(0, utf8_codepoint_byte_offset(s, static_cast<size_t>(f.precision))));
        len = f.precision;
    } else {
        body = std::string(s);
        len = static_cast<int64_t>(utf8_codepoint_count(s));
    }
    return natpy_format_align(std::move(body), len, f, f.align == 0 ? '<' : f.align);
}

// ---- conversions (`!r` / `!s` / `!a`) ----------------------------------

// ascii(): repr() with every non-ASCII codepoint escaped.
inline std::string natpy_ascii_escape_utf8(std::string_view repr) {
    std::string out;
    size_t i = 0;
    while (i < repr.size()) {
        unsigned char c = static_cast<unsigned char>(repr[i]);
        if (c < 0x80) {
            out += static_cast<char>(c);
            ++i;
            continue;
        }
        size_t len = utf8_codepoint_length(c);
        uint32_t cp = utf8_decode_codepoint(repr.substr(i, len));
        char buf[16];
        if (cp <= 0xFF) std::snprintf(buf, sizeof(buf), "\\x%02x", cp);
        else if (cp <= 0xFFFF) std::snprintf(buf, sizeof(buf), "\\u%04x", cp);
        else std::snprintf(buf, sizeof(buf), "\\U%08x", cp);
        out += buf;
        i += len;
    }
    return out;
}

template <typename T>
std::string natpy_ascii_utf8(const T& v) {
    return natpy_ascii_escape_utf8(natpy_repr_utf8(v));
}

// ---- dispatch ----------------------------------------------------------

[[noreturn]] inline void natpy_format_unsupported(const std::string& type_name) {
    natpy_format_type_error("unsupported format string passed to " + type_name + ".__format__");
}

inline std::string natpy_format_utf8(double v, std::string_view spec) { return natpy_format_float(v, spec); }
inline std::string natpy_format_utf8(std::nullptr_t, std::string_view spec) {
    if (!spec.empty()) natpy_format_unsupported("NoneType");
    return "None";
}

// Forward declarations: the overloads below call each other on primitives, which ADL can't find.
template <typename T>
    requires NatpyHasBytes<T>
std::string natpy_format_utf8(const Ref<T>& v, std::string_view spec);
template <typename T>
    requires std::is_base_of_v<object, T> && (!NatpyHasBytes<T>)
std::string natpy_format_utf8(T* v, std::string_view spec);
template <typename T>
    requires std::is_base_of_v<object, T> && (!NatpyHasBytes<T>) && (!std::is_base_of_v<NatPy::rt::type, T>)
std::string natpy_format_utf8(const T& v, std::string_view spec);
template <typename T>
    requires std::is_base_of_v<object, T> && (!NatpyHasBytes<T>)
std::string natpy_format_utf8(const Ref<T>& v, std::string_view spec);
template <typename T>
std::string natpy_format_utf8(const std::optional<T>& v, std::string_view spec);
template <typename T>
std::string natpy_format_utf8(const NullableRef<T>& v, std::string_view spec);
template <typename... Ts>
std::string natpy_format_utf8(const std::tuple<Ts...>& v, std::string_view spec);
template <typename T>
    requires NatpyCompiledValueType<T>
std::string natpy_format_utf8(const T& v, std::string_view spec);
template <typename T>
    requires(!std::is_base_of_v<object, T>) && (!NatpyCompiledValueType<T>)
std::string natpy_format_utf8(const T& v, std::string_view spec);

template <typename T>
    requires NatpyHasBytes<T>
std::string natpy_format_utf8(const Ref<T>& v, std::string_view spec) {
    if (!v) {
        if (!spec.empty()) natpy_format_unsupported("NoneType");
        return "None";
    }
    return natpy_format_str(v->bytes(), spec);
}

// Any object goes through its virtual hook: a compiled class's own `__format__`,
// a boxed primitive, a str, or object's default (str() for "", else TypeError).
template <typename T>
    requires std::is_base_of_v<object, T> && (!NatpyHasBytes<T>)
std::string natpy_format_utf8(T* v, std::string_view spec) {
    if (v == nullptr) {
        if (!spec.empty()) natpy_format_unsupported("NoneType");
        return "None";
    }
    if constexpr (std::is_base_of_v<NatPy::rt::type, T>) {
        if (!spec.empty()) natpy_format_unsupported("type");
        return natpy_str_utf8(v);
    } else {
        return const_cast<std::remove_cv_t<T>*>(v)->natpy_dynamic_format_utf8(spec);
    }
}

template <typename T>
    requires std::is_base_of_v<object, T> && (!NatpyHasBytes<T>) && (!std::is_base_of_v<NatPy::rt::type, T>)
std::string natpy_format_utf8(const T& v, std::string_view spec) {
    return natpy_format_utf8(const_cast<T*>(&v), spec);
}

template <typename T>
    requires std::is_base_of_v<object, T> && (!NatpyHasBytes<T>)
std::string natpy_format_utf8(const Ref<T>& v, std::string_view spec) {
    if (!v) return natpy_format_utf8(static_cast<T*>(nullptr), spec);
    if constexpr (std::is_base_of_v<NatPy::rt::type, T>) {
        if (!spec.empty()) natpy_format_unsupported("type");
        return natpy_str_utf8(v);
    } else {
        return natpy_format_utf8(v.operator->(), spec);
    }
}

template <typename T>
std::string natpy_format_utf8(const std::optional<T>& v, std::string_view spec) {
    if (!v.has_value()) {
        if (!spec.empty()) natpy_format_unsupported("NoneType");
        return "None";
    }
    return natpy_format_utf8(*v, spec);
}

template <typename T>
std::string natpy_format_utf8(const NullableRef<T>& v, std::string_view spec) {
    if (v.is_none()) {
        if (!spec.empty()) natpy_format_unsupported("NoneType");
        return "None";
    }
    return natpy_format_utf8(v.unwrap(), spec);
}

template <typename... Ts>
std::string natpy_format_utf8(const std::tuple<Ts...>& v, std::string_view spec) {
    if (!spec.empty()) natpy_format_unsupported("tuple");
    return natpy_str_utf8(v);
}

template <typename T>
concept NatpyHasDunderFormat = requires(T& t) {
    { t.__format__(std::declval<Ref<NatPy::builtins::str>>()) } -> std::convertible_to<Ref<NatPy::builtins::str>>;
};

// A value type: its own `__format__`, else an enum's str(), else str() for "" only.
template <typename T>
    requires NatpyCompiledValueType<T>
std::string natpy_format_utf8(const T& v, std::string_view spec) {
    if constexpr (NatpyHasDunderFormat<T>) {
        using S = typename natpy_format_dependent_str<T>::type;
        return natpy_str_utf8(const_cast<T&>(v).__format__(natpy_make_ref<S>(std::string(spec))));
    } else if constexpr (std::is_base_of_v<EnumType, typename T::type_npy7>) {
        return natpy_format_str(natpy_str_utf8(v), spec);
    } else {
        if (!spec.empty()) natpy_format_unsupported(std::string(T::s__class__()->__name__));
        return natpy_str_utf8(v);
    }
}

// Any other static type (a narrower integer, a raw cpp-glue struct, ...).
template <typename T>
    requires(!std::is_base_of_v<object, T>) && (!NatpyCompiledValueType<T>)
std::string natpy_format_utf8(const T& v, std::string_view spec) {
    if constexpr (std::is_same_v<T, bool>) {
        return natpy_format_bool<T>(v, spec);
    } else if constexpr (std::is_integral_v<T>) {
        if (spec.empty()) return std::to_string(v);
        if constexpr (std::is_unsigned_v<T>) return natpy_format_int_parts<T>(false, static_cast<uint64_t>(v), spec, "int");
        else return natpy_format_int<T>(static_cast<int64_t>(v), spec);
    } else if constexpr (std::is_floating_point_v<T>) {
        return natpy_format_float(static_cast<double>(v), spec, "float", std::is_same_v<T, float>);
    } else {
        if (!spec.empty()) natpy_format_unsupported("object");
        return natpy_str_utf8(v);
    }
}

// object's default `__format__` (CPython's object.__format__).
inline std::string object::natpy_default_format_utf8(std::string_view spec) {
    if (!spec.empty()) natpy_format_unsupported(std::string(__class__()->__name__));
    return natpy_dynamic_str_utf8();
}

template <typename T>
std::string natpy_boxed_format_utf8(const T& v, std::string_view spec) {
    if constexpr (requires { natpy_format_utf8(v, spec); }) {
        return natpy_format_utf8(v, spec);
    } else {
        return natpy_boxed_str_utf8(v);
    }
}

// A class's `format()` for an `object`-typed operand (its NatpyDynOps entry, type_info.h).
template <typename T>
std::string natpy_dynamic_format_utf8_of(T* self, std::string_view spec) {
    if constexpr (NatpyHasDunderFormat<T>) {
        using S = typename natpy_format_dependent_str<T>::type;
        return natpy_str_utf8(self->__format__(natpy_make_ref<S>(std::string(spec))));
    } else if constexpr (NatpyHasBytes<T>) {
        return natpy_format_str(self->bytes(), spec);
    } else {
        return self->NatPy::rt::object::natpy_default_format_utf8(spec);
    }
}

// Conversion-flag forms: `!r`/`!s`/`!a` stringify first, then format as str.
template <typename T>
std::string natpy_format_repr_utf8(const T& v, std::string_view spec) {
    return natpy_format_str(natpy_repr_utf8(v), spec);
}
template <typename T>
std::string natpy_format_str_utf8(const T& v, std::string_view spec) {
    return natpy_format_str(natpy_str_utf8(v), spec);
}
template <typename T>
std::string natpy_format_ascii_utf8(const T& v, std::string_view spec) {
    return natpy_format_str(natpy_ascii_utf8(v), spec);
}

// `!a` of an enum member: its repr's own text.
template <typename T, typename R>
std::string natpy_format_ascii_utf8(const NatpyEnumMember<T, R>& m, std::string_view spec) {
    return natpy_format_str(natpy_repr_utf8(m), spec);
}

// ---- printf-style `str % args` (strings.md §8) ---------------------------

enum class NatpyPercentKind { Int, Float, Str, Bytes, None, Other };

template <typename T>
struct is_std_tuple : std::false_type {};
template <typename... Ts>
struct is_std_tuple<std::tuple<Ts...>> : std::true_type {};

// One `%` operand, type-erased: its numeric/str payload, and what its str()/repr() need. A reference operand is
// `obj` (kept alive by `keep` when it came in as a handle) and formats through its vtable; an int, float, bool or None
// formats from the payload; only another value type carries the `to_str_fn`/`to_repr_fn` thunks, so the common
// operands instantiate no `std::function` per operand type.
struct NatpyPercentArg {
    NatpyPercentKind kind = NatpyPercentKind::Other;
    int64_t i = 0;
    double f = 0.0;
    std::string s;
    std::string type_name = "object";
    object* obj = nullptr;
    NullableRef<object> keep;
    std::function<std::string()> to_str_fn;
    std::function<std::string()> to_repr_fn;

    std::string to_str() const;
    std::string to_repr() const;
};

inline NatpyPercentArg natpy_percent_none();
inline NatpyPercentArg natpy_percent_arg(std::nullptr_t) { return natpy_percent_none(); }
template <typename T>
NatpyPercentArg natpy_percent_arg(const T& v);
template <typename T>
NatpyPercentArg natpy_percent_arg(const std::optional<T>& v);
template <typename T>
NatpyPercentArg natpy_percent_arg(const NullableRef<T>& v);
template <typename T>
    requires std::is_base_of_v<object, T>
NatpyPercentArg natpy_percent_arg(T* v);
template <typename T>
    requires std::is_base_of_v<object, T>
NatpyPercentArg natpy_percent_arg(const Ref<T>& v);

inline NatpyPercentArg natpy_percent_none() {
    NatpyPercentArg a;
    a.kind = NatpyPercentKind::None;
    a.type_name = "NoneType";
    return a;
}

inline std::string NatpyPercentArg::to_str() const {
    if (obj != nullptr) {
        if (kind == NatpyPercentKind::Str) return s;
        if (auto* t = natpy_try_cast<type>(obj)) return natpy_repr_utf8(t);
        return obj->natpy_dynamic_str_utf8();
    }
    if (to_str_fn) return to_str_fn();
    return to_repr();
}

inline std::string NatpyPercentArg::to_repr() const {
    if (to_repr_fn) return to_repr_fn();
    if (obj != nullptr) {
        if (auto* t = natpy_try_cast<type>(obj)) return natpy_repr_utf8(t);
        return obj->natpy_dynamic_repr_utf8();
    }
    switch (kind) {
        case NatpyPercentKind::None: return "None";
        case NatpyPercentKind::Int: return type_name == "bool" ? natpy_repr_utf8(i != 0) : natpy_repr_utf8(i);
        case NatpyPercentKind::Float: return natpy_repr_utf8(f);
        default: return "<" + type_name + " object>";
    }
}

// The one body every reference operand shares; `D` only defers `str`'s completeness to the point of use.
template <typename D = void>
NatpyPercentArg natpy_percent_object(object* o) {
    if (o == nullptr) return natpy_percent_none();
    NatpyPercentArg a;
    a.obj = o;
    object* p = o;
    using S = typename natpy_format_dependent_str<D>::type;
    if (auto* b = natpy_try_cast<Boxed<bool>>(o)) {
        a.kind = NatpyPercentKind::Int;
        a.i = b->value ? 1 : 0;
        a.f = static_cast<double>(a.i);
        a.type_name = "bool";
    } else if (auto* b = natpy_try_cast<Boxed<int64_t>>(o)) {
        a.kind = NatpyPercentKind::Int;
        a.i = b->value;
        a.f = static_cast<double>(b->value);
        a.type_name = "int";
    } else if (auto* b = natpy_try_cast<Boxed<double>>(o)) {
        a.kind = NatpyPercentKind::Float;
        a.f = b->value;
        a.type_name = "float";
    } else if (auto* str = natpy_try_cast<S>(o)) {
        a.kind = NatpyPercentKind::Str;
        a.s = std::string(str->bytes());
        a.type_name = "str";
    } else if (p->natpy_dynamic_bytes_payload(a.s)) {
        a.kind = NatpyPercentKind::Bytes;
        a.type_name = std::string(p->__class__()->__name__);
    } else {
        a.type_name = std::string(p->__class__()->__name__);
    }
    return a;
}

template <typename T>
    requires std::is_base_of_v<object, T>
NatpyPercentArg natpy_percent_arg(T* v) {
    return natpy_percent_object(const_cast<std::remove_cv_t<T>*>(v));
}

template <typename T>
    requires std::is_base_of_v<object, T>
NatpyPercentArg natpy_percent_arg(const Ref<T>& v) {
    if (!v) return natpy_percent_none();
    NatpyPercentArg a = natpy_percent_object(const_cast<std::remove_cv_t<T>*>(v.operator->()));
    a.keep = v;
    return a;
}

template <typename T>
NatpyPercentArg natpy_percent_arg(const std::optional<T>& v) {
    return v.has_value() ? natpy_percent_arg(*v) : natpy_percent_none();
}

template <typename T>
NatpyPercentArg natpy_percent_arg(const NullableRef<T>& v) {
    return v.is_none() ? natpy_percent_none() : natpy_percent_arg(v.unwrap());
}

template <typename T, typename R>
NatpyPercentArg natpy_percent_arg(const NatpyEnumMember<T, R>& m) {
    NatpyPercentArg a = natpy_percent_arg(m.value);
    a.to_str_fn = [m] { return natpy_str_utf8(m.value); };
    a.to_repr_fn = [m] { return natpy_repr_utf8(m); };
    return a;
}

template <typename T>
NatpyPercentArg natpy_percent_arg(const T& v) {
    if constexpr (std::is_base_of_v<object, T>) {
        return natpy_percent_arg(const_cast<T*>(&v));
    } else {
        NatpyPercentArg a;
        // A bool, int64 or double formats from its payload alone; any other value keeps thunks over its own copy.
        if constexpr (!std::is_same_v<T, bool> && !std::is_same_v<T, int64_t> && !std::is_same_v<T, double>) {
            // A function is held by its pointer.
            a.to_str_fn = [held = std::decay_t<T>(v)] { return natpy_str_utf8(held); };
            a.to_repr_fn = [held = std::decay_t<T>(v)] { return natpy_repr_utf8(held); };
        }
        if constexpr (std::is_same_v<T, bool>) {
            a.kind = NatpyPercentKind::Int;
            a.i = v ? 1 : 0;
            a.f = static_cast<double>(a.i);
            a.type_name = "bool";
        } else if constexpr (std::is_integral_v<T>) {
            a.kind = NatpyPercentKind::Int;
            a.i = static_cast<int64_t>(v);
            a.f = static_cast<double>(v);
            a.type_name = "int";
        } else if constexpr (std::is_floating_point_v<T>) {
            a.kind = NatpyPercentKind::Float;
            a.f = static_cast<double>(v);
            a.type_name = "float";
        } else if constexpr (NatpyCompiledValueType<T>) {
            a.type_name = std::string(T::s__class__()->__name__);
        } else if constexpr (is_std_tuple<T>::value) {
            a.type_name = "tuple";
        }
        return a;
    }
}

[[noreturn]] inline void natpy_percent_type_error(const std::string& msg) { natpy_format_type_error(msg); }

// Pads `body` (`len` codepoints) to `width`: left-justified, or right with `fill`.
inline std::string natpy_percent_pad(std::string body, int64_t len, int64_t width, bool left) {
    if (width <= len) return body;
    std::string pad(static_cast<size_t>(width - len), ' ');
    return left ? body + pad : pad + body;
}

template <typename D = void>
std::string natpy_percent_format_impl(std::string_view fmt, std::vector<NatpyPercentArg>& pos, bool tuple_mode,
                                      const std::function<NatpyPercentArg(const std::string&)>* mapping,
                                      bool bytes_mode = false, bool subscriptable = false) {
    std::string out;
    size_t argidx = 0;
    auto next_arg = [&]() -> NatpyPercentArg& {
        if (argidx >= pos.size()) natpy_percent_type_error("not enough arguments for format string");
        return pos[argidx++];
    };
    const size_t n = fmt.size();
    size_t i = 0;
    while (i < n) {
        char c = fmt[i];
        if (c != '%') {
            out += c;
            ++i;
            continue;
        }
        ++i;
        if (i < n && fmt[i] == '%') {
            out += '%';
            ++i;
            continue;
        }
        NatpyPercentArg keyed;
        bool has_key = false;
        if (i < n && fmt[i] == '(') {
            if (mapping == nullptr) natpy_percent_type_error("format requires a mapping");
            size_t start = ++i;
            int depth = 1;
            while (i < n && depth > 0) {
                if (fmt[i] == '(') ++depth;
                else if (fmt[i] == ')') --depth;
                if (depth > 0) ++i;
            }
            if (depth > 0) natpy_format_value_error("incomplete format key");
            keyed = (*mapping)(std::string(fmt.substr(start, i - start)));
            has_key = true;
            argidx = pos.size();  // CPython: a keyed field leaves no positional argument behind
            ++i;
        }
        bool left = false, plus = false, space = false, alt = false, zero = false;
        for (; i < n; ++i) {
            char f = fmt[i];
            if (f == '-') left = true;
            else if (f == '+') plus = true;
            else if (f == ' ') space = true;
            else if (f == '#') alt = true;
            else if (f == '0') zero = true;
            else break;
        }
        int64_t width = -1;
        if (i < n && fmt[i] == '*') {
            NatpyPercentArg& w = next_arg();
            if (w.kind != NatpyPercentKind::Int) natpy_percent_type_error("* wants int");
            width = w.i;
            if (width < 0) {
                left = true;
                width = -width;
            }
            ++i;
        } else {
            while (i < n && fmt[i] >= '0' && fmt[i] <= '9') width = (width < 0 ? 0 : width) * 10 + (fmt[i++] - '0');
        }
        int64_t prec = -1;
        if (i < n && fmt[i] == '.') {
            ++i;
            prec = 0;
            if (i < n && fmt[i] == '*') {
                NatpyPercentArg& p = next_arg();
                if (p.kind != NatpyPercentKind::Int) natpy_percent_type_error("* wants int");
                prec = p.i < 0 ? 0 : p.i;
                ++i;
            } else {
                while (i < n && fmt[i] >= '0' && fmt[i] <= '9') prec = prec * 10 + (fmt[i++] - '0');
            }
        }
        if (i < n && (fmt[i] == 'h' || fmt[i] == 'l' || fmt[i] == 'L')) ++i;
        if (i >= n) natpy_format_value_error("incomplete format");
        char conv = fmt[i];
        size_t conv_index = bytes_mode ? i : utf8_codepoint_count(fmt.substr(0, i));
        ++i;
        NatpyPercentArg& a = has_key ? keyed : next_arg();
        switch (conv) {
            case 's': case 'r': case 'a': case 'b': {
                std::string text;
                int64_t len = 0;
                if (bytes_mode) {
                    // `%s` and `%b` splice raw bytes; `%r` and `%a` splice the ASCII repr.
                    if (conv == 's' || conv == 'b') {
                        if (a.kind != NatpyPercentKind::Bytes) {
                            natpy_percent_type_error(
                                "%b requires a bytes-like object, or an object that implements __bytes__, not '" +
                                a.type_name + "'");
                        }
                        text = a.s;
                    } else {
                        text = natpy_ascii_escape_utf8(a.to_repr());
                    }
                    len = static_cast<int64_t>(text.size());
                    if (prec >= 0 && len > prec) {
                        text.resize(static_cast<size_t>(prec));
                        len = prec;
                    }
                } else {
                    if (conv == 'b') goto unsupported_conversion;
                    text = conv == 's' ? a.to_str() : conv == 'r' ? a.to_repr() : natpy_ascii_escape_utf8(a.to_repr());
                    len = static_cast<int64_t>(utf8_codepoint_count(text));
                    if (prec >= 0 && len > prec) {
                        text = text.substr(0, utf8_codepoint_byte_offset(text, static_cast<size_t>(prec)));
                        len = prec;
                    }
                }
                out += natpy_percent_pad(std::move(text), len, width, left);
                break;
            }
            case 'd': case 'i': case 'u': case 'x': case 'X': case 'o': {
                bool integer_only = conv == 'x' || conv == 'X' || conv == 'o';
                int64_t value = 0;
                if (a.kind == NatpyPercentKind::Int) {
                    value = a.i;
                } else if (a.kind == NatpyPercentKind::Float && !integer_only) {
                    if (std::isnan(a.f)) natpy_format_value_error("cannot convert float NaN to integer");
                    if (std::isinf(a.f)) natpy_throw_overflow_error("cannot convert float infinity to integer");
                    if (a.f >= 9223372036854775808.0 || a.f < -9223372036854775808.0) {
                        natpy_throw_overflow_error("float too large to fit in a 64-bit int");
                    }
                    value = static_cast<int64_t>(a.f);
                } else {
                    natpy_percent_type_error(std::string("%") + conv + " format: " +
                                             (integer_only ? "an integer" : "a real number") + " is required, not " +
                                             a.type_name);
                }
                bool neg = value < 0;
                uint64_t mag = neg ? static_cast<uint64_t>(0) - static_cast<uint64_t>(value) : static_cast<uint64_t>(value);
                int base = conv == 'o' ? 8 : (conv == 'x' || conv == 'X') ? 16 : 10;
                char buf[80];
                auto res = std::to_chars(buf, buf + sizeof(buf), mag, base);
                std::string digits(buf, res.ptr);
                if (conv == 'X') {
                    for (char& ch : digits) {
                        if (ch >= 'a') ch = static_cast<char>(ch - 'a' + 'A');
                    }
                }
                if (prec > static_cast<int64_t>(digits.size())) digits.insert(0, static_cast<size_t>(prec) - digits.size(), '0');
                std::string prefix = !alt ? "" : conv == 'o' ? "0o" : conv == 'x' ? "0x" : conv == 'X' ? "0X" : "";
                std::string sign = neg ? "-" : plus ? "+" : space ? " " : "";
                int64_t len = static_cast<int64_t>(sign.size() + prefix.size() + digits.size());
                if (zero && !left && width > len) digits.insert(0, static_cast<size_t>(width - len), '0');
                out += natpy_percent_pad(sign + prefix + digits, static_cast<int64_t>(sign.size() + prefix.size() + digits.size()),
                                         width, left);
                break;
            }
            case 'e': case 'E': case 'f': case 'F': case 'g': case 'G': {
                double value = 0.0;
                if (a.kind == NatpyPercentKind::Int || a.kind == NatpyPercentKind::Float) {
                    value = a.kind == NatpyPercentKind::Int ? static_cast<double>(a.i) : a.f;
                } else {
                    natpy_percent_type_error("must be real number, not " + a.type_name);
                }
                std::string spec;
                if (left) spec += '<';
                if (plus) spec += '+';
                else if (space) spec += ' ';
                if (alt) spec += '#';
                if (zero && !left) spec += '0';
                if (width >= 0) spec += std::to_string(width);
                spec += '.';
                spec += std::to_string(prec < 0 ? 6 : prec);
                spec += conv;
                out += natpy_format_float(value, spec);
                break;
            }
            case 'c': {
                std::string ch;
                if (bytes_mode) {
                    if (a.kind == NatpyPercentKind::Int) {
                        if (a.i < 0 || a.i > 255) natpy_throw_overflow_error("%c arg not in range(256)");
                        ch.assign(1, static_cast<char>(static_cast<unsigned char>(a.i)));
                    } else if (a.kind == NatpyPercentKind::Bytes && a.s.size() == 1) {
                        ch = a.s;
                    } else {
                        std::string got = a.kind == NatpyPercentKind::Bytes
                                              ? "a " + a.type_name + " object of length " + std::to_string(a.s.size())
                                              : a.type_name;
                        natpy_percent_type_error("%c requires an integer in range(256) or a single byte, not " + got);
                    }
                    out += natpy_percent_pad(std::move(ch), 1, width, left);
                    break;
                }
                if (a.kind == NatpyPercentKind::Int) {
                    if (a.i < 0 || a.i > 0x10FFFF) natpy_throw_overflow_error("%c arg not in range(0x110000)");
                    ch = utf8_encode_codepoint(static_cast<uint32_t>(a.i));
                } else if (a.kind == NatpyPercentKind::Str) {
                    size_t len = utf8_codepoint_count(a.s);
                    if (len != 1) {
                        natpy_percent_type_error("%c requires an int or a unicode character, not a string of length " +
                                                 std::to_string(len));
                    }
                    ch = a.s;
                } else {
                    natpy_percent_type_error("%c requires an int or a unicode character, not " +
                                             (a.obj != nullptr ? natpy_qualified_type_name(a.obj->__class__()) : a.type_name));
                }
                out += natpy_percent_pad(std::move(ch), 1, width, left);
                break;
            }
            default:
            unsupported_conversion: {
                char hex[16];
                std::snprintf(hex, sizeof(hex), "0x%x", static_cast<unsigned>(static_cast<unsigned char>(conv)));
                natpy_format_value_error(std::string("unsupported format character '") + conv + "' (" + hex +
                                         ") at index " + std::to_string(conv_index));
            }
        }
    }
    if (mapping == nullptr && !subscriptable && argidx < pos.size()) {
        natpy_percent_type_error(bytes_mode ? "not all arguments converted during bytes formatting"
                                            : "not all arguments converted during string formatting");
    }
    (void)tuple_mode;
    return out;
}

inline bool object::natpy_dynamic_percent_tuple(std::vector<NatpyPercentArg>&) { return false; }
inline bool object::natpy_dynamic_percent_mapping(const std::string&, NatpyPercentArg&) { return false; }

template <typename T>
bool natpy_boxed_percent_tuple(const T& v, std::vector<NatpyPercentArg>& out) {
    if constexpr (is_std_tuple<T>::value) {
        std::apply([&](const auto&... elems) { (out.push_back(natpy_percent_arg(elems)), ...); }, v);
        return true;
    } else {
        (void)v;
        (void)out;
        return false;
    }
}

// dict[K, V]'s override: a dict whose keys may be `str`s is a `%(key)` mapping.
template <typename K, typename D>
bool natpy_dict_percent_mapping(const D* d, const std::string& key, NatpyPercentArg& out) {
    using S = typename natpy_format_dependent_str<D>::type;
    if constexpr (std::is_constructible_v<K, Ref<S>>) {
        out = natpy_percent_arg(d->getitem(K(natpy_make_ref<S>(key))));
        return true;
    } else {
        (void)d;
        (void)key;
        (void)out;
        return false;
    }
}

// `fmt % (a, b, ...)` with a tuple display: each element is one argument.
template <typename... Args>
std::string natpy_percent_format_tuple(std::string_view fmt, const Args&... args) {
    std::vector<NatpyPercentArg> pos;
    pos.reserve(sizeof...(Args));
    (pos.push_back(natpy_percent_arg(args)), ...);
    return natpy_percent_format_impl<void>(fmt, pos, true, nullptr);
}

template <typename... Ts>
std::string natpy_percent_format(std::string_view fmt, const std::tuple<Ts...>& t) {
    return std::apply([&](const Ts&... elems) { return natpy_percent_format_tuple(fmt, elems...); }, t);
}

// `fmt % x` for a single non-tuple, non-mapping value. One that is `subscriptable` may be left unread.
template <typename T>
std::string natpy_percent_format(std::string_view fmt, const T& v, bool subscriptable = false) {
    std::vector<NatpyPercentArg> pos;
    object* dyn = nullptr;
    if constexpr (is_ref<T>::value) {
        if (v) dyn = v.operator->();
    } else if constexpr (is_nullable_ref<T>::value) {
        if (!v.is_none()) dyn = v.unwrap().operator->();
    }
    if (dyn != nullptr && dyn->natpy_dynamic_percent_tuple(pos)) {
        return natpy_percent_format_impl<void>(fmt, pos, true, nullptr);
    }
    pos.push_back(natpy_percent_arg(v));
    if (dyn != nullptr && fmt.find("%(") != std::string_view::npos) {
        std::function<NatpyPercentArg(const std::string&)> lookup = [dyn](const std::string& key) {
            NatpyPercentArg out;
            if (!dyn->natpy_dynamic_percent_mapping(key, out)) natpy_percent_type_error("format requires a mapping");
            return out;
        };
        return natpy_percent_format_impl<void>(fmt, pos, false, &lookup);
    }
    return natpy_percent_format_impl<void>(fmt, pos, false, nullptr, false, subscriptable);
}

// `fmt % d` for a `dict[str, V]`: `%(key)` looks keys up; a bare `%s` uses the dict itself.
template <typename D>
std::string natpy_percent_format_mapping(std::string_view fmt, const D& d) {
    using S = typename natpy_format_dependent_str<D>::type;
    std::vector<NatpyPercentArg> pos;
    pos.push_back(natpy_percent_arg(d));
    std::function<NatpyPercentArg(const std::string&)> lookup = [&d](const std::string& key) {
        NatpyPercentArg out;
        if (!d->natpy_dynamic_percent_mapping(key, out)) natpy_throw_key_error(natpy_make_ref<S>(key));
        return out;
    };
    return natpy_percent_format_impl<void>(fmt, pos, false, &lookup);
}

// The packed bytes of a `bytes`/`bytearray`, and a new one (`B`) of the bytes in `data`.
template <typename B>
std::string_view natpy_bytes_view(const Ref<B>& b) {
    const auto& packed = b->natpy_storage();
    return {reinterpret_cast<const char*>(packed.data()), packed.size()};
}
template <typename B>
Ref<B> natpy_bytes_of(const std::string& data) {
    Ref<B> out = natpy_make_ref<B>();
    out->natpy_assign_bytes(reinterpret_cast<const uint8_t*>(data.data()), data.size());
    return out;
}

// `bytes % args` (strings.md §8): the same engine in bytes mode, without `%(key)` mappings.
template <typename... Args>
std::string natpy_percent_format_bytes_tuple(std::string_view fmt, const Args&... args) {
    std::vector<NatpyPercentArg> pos;
    pos.reserve(sizeof...(Args));
    (pos.push_back(natpy_percent_arg(args)), ...);
    return natpy_percent_format_impl<void>(fmt, pos, true, nullptr, true);
}

template <typename... Ts>
std::string natpy_percent_format_bytes(std::string_view fmt, const std::tuple<Ts...>& t) {
    return std::apply([&](const Ts&... elems) { return natpy_percent_format_bytes_tuple(fmt, elems...); }, t);
}

template <typename T>
std::string natpy_percent_format_bytes(std::string_view fmt, const T& v, bool subscriptable = false) {
    std::vector<NatpyPercentArg> pos;
    object* dyn = nullptr;
    if constexpr (is_ref<T>::value) {
        if (v) dyn = v.operator->();
    } else if constexpr (is_nullable_ref<T>::value) {
        if (!v.is_none()) dyn = v.unwrap().operator->();
    }
    if (dyn != nullptr && dyn->natpy_dynamic_percent_tuple(pos)) {
        return natpy_percent_format_impl<void>(fmt, pos, true, nullptr, true);
    }
    pos.push_back(natpy_percent_arg(v));
    return natpy_percent_format_impl<void>(fmt, pos, false, nullptr, true, subscriptable);
}

// `format(value, spec)`; a template so `str` need only be complete at instantiation.
template <typename T>
Ref<NatPy::builtins::str> natpy_format(const T& v, std::string_view spec) {
    return natpy_make_ref<NatPy::builtins::str>(natpy_format_utf8(v, spec));
}

// What a `T` bound by a Protocol answers `x.__lt__(3)` with where it stands for a number: the names are the checker's
// primitive_provides.
template <typename T>
struct NatpyNumberMembers {
    T value;
    const NatpyNumberMembers* operator->() const { return this; }

    template <typename U>
    bool __eq__(const U& o) const {
        if constexpr (std::is_arithmetic_v<U>) return value == o;
        else return natpy_box(value)->natpy_dynamic_eq(o.get());
    }
    template <typename U>
    bool __ne__(const U& o) const { return !__eq__(o); }
    template <typename U>
    bool __lt__(U o) const { return value < o; }
    template <typename U>
    bool __le__(U o) const { return value <= o; }
    template <typename U>
    bool __gt__(U o) const { return value > o; }
    template <typename U>
    bool __ge__(U o) const { return value >= o; }
    template <typename U>
    auto __add__(U o) const { return natpy_arith_add(value, o); }
    template <typename U>
    auto __sub__(U o) const { return natpy_arith_sub(value, o); }
    template <typename U>
    auto __mul__(U o) const { return natpy_arith_mul(value, o); }
    template <typename U>
    double __truediv__(U o) const {
        if constexpr (std::is_integral_v<T> && std::is_integral_v<U>) {
            return natpy_truediv(static_cast<int64_t>(value), static_cast<int64_t>(o));
        } else {
            return natpy_truediv(static_cast<double>(value), static_cast<double>(o));
        }
    }
    template <typename U>
    auto __floordiv__(U o) const { return natpy_generic_floordiv(value, o); }
    template <typename U>
    auto __mod__(U o) const { return natpy_generic_mod(value, o); }
    template <typename U>
    auto __pow__(U o) const { return natpy_generic_pow(value, o); }
    auto __neg__() const { return natpy_arith_neg(value); }
    auto __pos__() const { return +value; }
    auto __abs__() const {
        if constexpr (std::is_floating_point_v<T>) return std::fabs(value);
        else return value < 0 ? natpy_arith_neg(value) : +value;
    }
    bool __bool__() const { return natpy_truthy(value); }
    int64_t __hash__() const { return natpy_hash(value); }
    auto __str__() const { return natpy_str(value); }
    auto __repr__() const { return natpy_repr(value); }
    template <typename S>
    auto __format__(const S& spec) const { return natpy_format(value, spec->bytes()); }
};

}  // namespace rt
}  // namespace NatPy
