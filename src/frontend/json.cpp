#include "json.h"

#include <algorithm>
#include <cctype>
#include <charconv>
#include <cmath>

namespace natpy::frontend::json {

namespace {

class Parser {
public:
    explicit Parser(const std::string& text) : text_(text) {}

    JsonValue parse_document() {
        skip_whitespace();
        JsonValue value = parse_value();
        skip_whitespace();
        if (pos_ != text_.size()) {
            fail("trailing content after JSON document");
        }
        return value;
    }

private:
    const std::string& text_;
    size_t pos_ = 0;

    [[noreturn]] void fail(const std::string& what) {
        throw JsonParseError("json: " + what + " at byte offset " + std::to_string(pos_));
    }

    // The next character, or NUL at the end of the text: a NUL is part of no JSON token, so whoever expects another
    // character fails on it.
    char peek() const { return pos_ < text_.size() ? text_[pos_] : '\0'; }

    // Skips the next character if it is `expected`.
    bool accept(char expected) {
        if (peek() != expected) return false;
        ++pos_;
        return true;
    }

    void expect(char expected) {
        if (!accept(expected)) fail(std::string("expected '") + expected + "'");
    }

    void skip_whitespace() {
        while (peek() == ' ' || peek() == '\t' || peek() == '\n' || peek() == '\r') ++pos_;
    }

    JsonValue parse_literal(const char* literal, JsonValue value) {
        const size_t length = std::char_traits<char>::length(literal);
        if (text_.compare(pos_, length, literal) != 0) fail(std::string("invalid literal (expected '") + literal + "')");
        pos_ += length;
        return value;
    }

    JsonValue parse_value() {
        switch (peek()) {
            case '{':
                return parse_object();
            case '[':
                return parse_array();
            case '"':
                return JsonValue(parse_string());
            case 't':
                return parse_literal("true", JsonValue(true));
            case 'f':
                return parse_literal("false", JsonValue(false));
            case 'n':
                return parse_literal("null", JsonValue());
            default:
                return parse_number();
        }
    }

    // `parse_item` once per comma-separated item, up to `close`.
    template <typename ParseItem>
    void parse_items(char close, ParseItem parse_item) {
        ++pos_;  // the opening bracket parse_value saw
        skip_whitespace();
        if (accept(close)) return;
        do {
            skip_whitespace();
            parse_item();
            skip_whitespace();
        } while (accept(','));
        expect(close);
    }

    JsonValue parse_object() {
        JsonObject object;
        parse_items('}', [&] {
            std::string key = parse_string();
            skip_whitespace();
            expect(':');
            skip_whitespace();
            object.emplace_back(std::move(key), parse_value());
        });
        return JsonValue(std::move(object));
    }

    JsonValue parse_array() {
        JsonArray array;
        parse_items(']', [&] { array.push_back(parse_value()); });
        return JsonValue(std::move(array));
    }

    std::string parse_string() {
        expect('"');
        std::string result;
        while (!accept('"')) {
            if (pos_ >= text_.size()) fail("unterminated string");
            if (accept('\\')) {
                result += parse_escape();
            } else {
                result += text_[pos_++];
            }
        }
        return result;
    }

    // What follows a backslash.
    std::string parse_escape() {
        static const std::string_view kEscapes = "\"\\/bfnrt";
        static const std::string_view kMeanings = "\"\\/\b\f\n\r\t";
        if (accept('u')) return parse_unicode_escape();
        const size_t at = kEscapes.find(peek());
        if (at == std::string_view::npos) fail("invalid escape sequence");
        ++pos_;
        return std::string(1, kMeanings[at]);
    }

    // Parses the 4 hex digits after `\u` and encodes the resulting code
    // point as UTF-8. Handles surrogate pairs (`\uD800`-`\uDBFF` followed by
    // a low surrogate) since natpy_ast_dump.py's `json.dump` may emit
    // non-ASCII source text (e.g. string literals/identifiers) this way by
    // default.
    std::string parse_unicode_escape() {
        uint32_t code_point = parse_hex4();
        if (code_point >= 0xD800 && code_point <= 0xDBFF && text_.compare(pos_, 2, "\\u") == 0) {
            const size_t second = pos_;
            pos_ += 2;
            const uint32_t low = parse_hex4();
            if (low >= 0xDC00 && low <= 0xDFFF) {
                code_point = 0x10000 + ((code_point - 0xD800) << 10) + (low - 0xDC00);
            } else {
                pos_ = second;  // an escape of its own
            }
        }
        return encode_utf8(code_point);
    }

    uint32_t parse_hex4() {
        uint32_t value = 0;
        const char* const digits = text_.data() + pos_;
        const char* const end = digits + std::min<size_t>(4, text_.size() - pos_);
        if (std::from_chars(digits, end, value, 16).ptr != digits + 4) fail("invalid \\u escape (4 hex digits required)");
        pos_ += 4;
        return value;
    }

    static std::string encode_utf8(uint32_t code_point) {
        std::string out;
        if (code_point <= 0x7F) {
            out += static_cast<char>(code_point);
        } else if (code_point <= 0x7FF) {
            out += static_cast<char>(0xC0 | (code_point >> 6));
            out += static_cast<char>(0x80 | (code_point & 0x3F));
        } else if (code_point <= 0xFFFF) {
            out += static_cast<char>(0xE0 | (code_point >> 12));
            out += static_cast<char>(0x80 | ((code_point >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (code_point & 0x3F));
        } else {
            out += static_cast<char>(0xF0 | (code_point >> 18));
            out += static_cast<char>(0x80 | ((code_point >> 12) & 0x3F));
            out += static_cast<char>(0x80 | ((code_point >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (code_point & 0x3F));
        }
        return out;
    }

    void skip_digits(const char* what) {
        if (!std::isdigit(static_cast<unsigned char>(peek()))) fail(what);
        while (std::isdigit(static_cast<unsigned char>(peek()))) ++pos_;
    }

    JsonValue parse_number() {
        const size_t start = pos_;
        bool is_double = false;
        accept('-');
        skip_digits("invalid number");
        if (accept('.')) {
            is_double = true;
            skip_digits("invalid number (digits required after '.')");
        }
        if (accept('e') || accept('E')) {
            is_double = true;
            if (!accept('+')) accept('-');
            skip_digits("invalid number (digits required in exponent)");
        }
        std::string literal = text_.substr(start, pos_ - start);
        if (is_double) {
            return JsonValue(JsonValue::parse_double(literal));
        }
        try {
            return JsonValue(static_cast<int64_t>(std::stoll(literal)));
        } catch (const std::out_of_range&) {
            // An integer literal too large for int64_t keeps its digits (JsonValue::big_int).
            return JsonValue::big_int(literal);
        }
    }
};

}  // namespace

JsonValue parse(const std::string& text) {
    Parser parser(text);
    return parser.parse_document();
}

std::string json_quote(std::string_view text) {
    static const char hex_digits[] = "0123456789abcdef";
    std::string out;
    out.reserve(text.size() + 2);
    out += '"';
    for (const char ch : text) {
        const unsigned char c = static_cast<unsigned char>(ch);
        switch (c) {
            case '"':
                out += "\\\"";
                break;
            case '\\':
                out += "\\\\";
                break;
            case '\b':
                out += "\\b";
                break;
            case '\f':
                out += "\\f";
                break;
            case '\n':
                out += "\\n";
                break;
            case '\r':
                out += "\\r";
                break;
            case '\t':
                out += "\\t";
                break;
            default:
                if (c < 0x20) {
                    out += "\\u00";
                    out += hex_digits[(c >> 4) & 0xF];
                    out += hex_digits[c & 0xF];
                } else {
                    out += ch;
                }
        }
    }
    out += '"';
    return out;
}

}  // namespace natpy::frontend::json
