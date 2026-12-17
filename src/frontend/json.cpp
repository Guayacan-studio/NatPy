#include "json.h"

#include <cctype>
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

    bool at_end() const { return pos_ >= text_.size(); }

    char peek() {
        if (at_end()) {
            fail("unexpected end of input");
        }
        return text_[pos_];
    }

    char advance() {
        char c = peek();
        ++pos_;
        return c;
    }

    void expect(char expected) {
        if (at_end() || text_[pos_] != expected) {
            fail(std::string("expected '") + expected + "'");
        }
        ++pos_;
    }

    void skip_whitespace() {
        while (!at_end()) {
            char c = text_[pos_];
            if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                ++pos_;
            } else {
                break;
            }
        }
    }

    bool consume_literal(const char* literal) {
        size_t len = std::char_traits<char>::length(literal);
        if (text_.compare(pos_, len, literal) == 0) {
            pos_ += len;
            return true;
        }
        return false;
    }

    JsonValue parse_value() {
        if (at_end()) {
            fail("unexpected end of input while expecting a value");
        }
        switch (peek()) {
            case '{':
                return parse_object();
            case '[':
                return parse_array();
            case '"':
                return JsonValue(parse_string());
            case 't':
                if (consume_literal("true")) {
                    return JsonValue(true);
                }
                fail("invalid literal (expected 'true')");
            case 'f':
                if (consume_literal("false")) {
                    return JsonValue(false);
                }
                fail("invalid literal (expected 'false')");
            case 'n':
                if (consume_literal("null")) {
                    return JsonValue();
                }
                fail("invalid literal (expected 'null')");
            default:
                return parse_number();
        }
    }

    JsonValue parse_object() {
        expect('{');
        JsonObject object;
        skip_whitespace();
        if (!at_end() && peek() == '}') {
            ++pos_;
            return JsonValue(std::move(object));
        }
        while (true) {
            skip_whitespace();
            if (at_end() || peek() != '"') {
                fail("expected string key in object");
            }
            std::string key = parse_string();
            skip_whitespace();
            expect(':');
            skip_whitespace();
            JsonValue value = parse_value();
            object.emplace_back(std::move(key), std::move(value));
            skip_whitespace();
            if (at_end()) {
                fail("unterminated object");
            }
            char c = advance();
            if (c == ',') {
                continue;
            }
            if (c == '}') {
                break;
            }
            fail("expected ',' or '}' in object");
        }
        return JsonValue(std::move(object));
    }

    JsonValue parse_array() {
        expect('[');
        JsonArray array;
        skip_whitespace();
        if (!at_end() && peek() == ']') {
            ++pos_;
            return JsonValue(std::move(array));
        }
        while (true) {
            skip_whitespace();
            array.push_back(parse_value());
            skip_whitespace();
            if (at_end()) {
                fail("unterminated array");
            }
            char c = advance();
            if (c == ',') {
                continue;
            }
            if (c == ']') {
                break;
            }
            fail("expected ',' or ']' in array");
        }
        return JsonValue(std::move(array));
    }

    std::string parse_string() {
        expect('"');
        std::string result;
        while (true) {
            if (at_end()) {
                fail("unterminated string");
            }
            char c = advance();
            if (c == '"') {
                break;
            }
            if (c == '\\') {
                if (at_end()) {
                    fail("unterminated escape sequence");
                }
                char esc = advance();
                switch (esc) {
                    case '"':
                        result += '"';
                        break;
                    case '\\':
                        result += '\\';
                        break;
                    case '/':
                        result += '/';
                        break;
                    case 'b':
                        result += '\b';
                        break;
                    case 'f':
                        result += '\f';
                        break;
                    case 'n':
                        result += '\n';
                        break;
                    case 'r':
                        result += '\r';
                        break;
                    case 't':
                        result += '\t';
                        break;
                    case 'u':
                        result += parse_unicode_escape();
                        break;
                    default:
                        fail("invalid escape sequence");
                }
            } else {
                result += c;
            }
        }
        return result;
    }

    // Parses the 4 hex digits after `\u` and encodes the resulting code
    // point as UTF-8. Handles surrogate pairs (`\uD800`-`\uDBFF` followed by
    // a low surrogate) since natpy_ast_dump.py's `json.dump` may emit
    // non-ASCII source text (e.g. string literals/identifiers) this way by
    // default.
    std::string parse_unicode_escape() {
        uint32_t code_point = parse_hex4();
        if (code_point >= 0xD800 && code_point <= 0xDBFF) {
            if (pos_ + 1 < text_.size() && text_[pos_] == '\\' && text_[pos_ + 1] == 'u') {
                size_t save = pos_;
                pos_ += 2;
                uint32_t low = parse_hex4();
                if (low >= 0xDC00 && low <= 0xDFFF) {
                    code_point = 0x10000 + ((code_point - 0xD800) << 10) + (low - 0xDC00);
                } else {
                    pos_ = save;
                }
            }
        }
        return encode_utf8(code_point);
    }

    uint32_t parse_hex4() {
        if (pos_ + 4 > text_.size()) {
            fail("truncated \\u escape");
        }
        uint32_t value = 0;
        for (int i = 0; i < 4; ++i) {
            char c = text_[pos_++];
            value <<= 4;
            if (c >= '0' && c <= '9') {
                value |= static_cast<uint32_t>(c - '0');
            } else if (c >= 'a' && c <= 'f') {
                value |= static_cast<uint32_t>(c - 'a' + 10);
            } else if (c >= 'A' && c <= 'F') {
                value |= static_cast<uint32_t>(c - 'A' + 10);
            } else {
                fail("invalid hex digit in \\u escape");
            }
        }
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

    JsonValue parse_number() {
        size_t start = pos_;
        bool is_double = false;
        if (!at_end() && peek() == '-') {
            ++pos_;
        }
        if (at_end() || !std::isdigit(static_cast<unsigned char>(peek()))) {
            fail("invalid number");
        }
        while (!at_end() && std::isdigit(static_cast<unsigned char>(peek()))) {
            ++pos_;
        }
        if (!at_end() && peek() == '.') {
            is_double = true;
            ++pos_;
            if (at_end() || !std::isdigit(static_cast<unsigned char>(peek()))) {
                fail("invalid number (digits required after '.')");
            }
            while (!at_end() && std::isdigit(static_cast<unsigned char>(peek()))) {
                ++pos_;
            }
        }
        if (!at_end() && (peek() == 'e' || peek() == 'E')) {
            is_double = true;
            ++pos_;
            if (!at_end() && (peek() == '+' || peek() == '-')) {
                ++pos_;
            }
            if (at_end() || !std::isdigit(static_cast<unsigned char>(peek()))) {
                fail("invalid number (digits required in exponent)");
            }
            while (!at_end() && std::isdigit(static_cast<unsigned char>(peek()))) {
                ++pos_;
            }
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
