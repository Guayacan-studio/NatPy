// json.h -- a small, self-contained recursive-descent JSON parser scoped to
// exactly what tools/natpy_ast_dump.py's output needs (objects, arrays,
// strings with the standard escapes, numbers as int64_t-or-double,
// true/false/null). It is NOT a general-purpose RFC 8259 validator/parser --
// no third-party JSON library is pulled in per the project's constraints, so
// this exists purely to turn one specific producer's output into a tree we
// can walk.
//
// This is an implementation detail of src/frontend/ast.cpp (which builds
// AstNode/AstValue out of a JsonValue tree) and is deliberately kept out of
// natpy::frontend's public API surface: it lives in natpy::frontend::json,
// a sub-namespace ast.h does not re-export.
//
// `json_quote` is the one writer-side helper: every JSON document natpy
// itself produces (the bundle manifest, `--list-variants`, artifact lines,
// wheel markers) quotes its strings through it.
#pragma once

#include <cstdint>
#include <memory>
#include <stdexcept>
#include <cstdlib>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace natpy::frontend::json {

// Thrown on any malformed input. Message includes a byte offset into the
// input to help debugging, though callers of parser.h never need to expose
// this directly -- a JSON parse failure on natpy_ast_dump.py's own output
// indicates an internal-consistency bug (the producer and consumer
// disagreeing on shape), not a NatPy source error.
class JsonParseError : public std::runtime_error {
public:
    explicit JsonParseError(const std::string& message) : std::runtime_error(message) {}
};

class JsonValue;

enum class JsonType {
    Null,
    Bool,
    Int,
    Double,
    String,
    Array,
    Object,
};

// An object is represented as an ordered list of (key, value) pairs rather
// than a map: it preserves the field order natpy_ast_dump.py emits (which
// itself preserves ast.iter_fields()'s declaration order), which ast.h's
// AstNode wants to carry through to its own `fields` map.
using JsonObject = std::vector<std::pair<std::string, JsonValue>>;
using JsonArray = std::vector<JsonValue>;

// A JSON value. Numbers are stored as int64_t when the source literal has no
// `.`/exponent and fits in an int64_t, otherwise as double -- this matches
// what natpy_ast_dump.py actually emits (Python `int` line/col offsets and
// small integer literals vs. `float` constants) closely enough without
// needing arbitrary-precision arithmetic.
class JsonValue {
public:
    JsonValue() : type_(JsonType::Null) {}
    explicit JsonValue(bool value) : type_(JsonType::Bool), bool_(value) {}
    explicit JsonValue(int64_t value) : type_(JsonType::Int), int_(value) {}
    explicit JsonValue(double value) : type_(JsonType::Double), double_(value) {}
    explicit JsonValue(std::string value) : type_(JsonType::String), string_(std::move(value)) {}
    explicit JsonValue(JsonArray value) : type_(JsonType::Array), array_(std::move(value)) {}
    explicit JsonValue(JsonObject value) : type_(JsonType::Object), object_(std::move(value)) {}

    JsonType type() const { return type_; }
    bool is_null() const { return type_ == JsonType::Null; }

    bool as_bool() const { return bool_; }
    int64_t as_int() const { return int_; }
    double as_double() const { return double_; }
    // The digits of an integer literal too large for int64_t, which is stored as its nearest double;
    // empty for every other value.
    const std::string& big_int_digits() const { return big_int_digits_; }
    // A decimal literal as the nearest double, as Python reads it: a subnormal stays subnormal and an overflow is
    // infinity (std::stod throws for both).
    static double parse_double(const std::string& literal) { return std::strtod(literal.c_str(), nullptr); }
    static JsonValue big_int(std::string digits) {
        JsonValue v(parse_double(digits));
        v.big_int_digits_ = std::move(digits);
        return v;
    }
    const std::string& as_string() const { return string_; }
    const JsonArray& as_array() const { return array_; }
    const JsonObject& as_object() const { return object_; }

    // The value of `key`; nullptr if this is not an object (which has no members) or the key is absent.
    const JsonValue* find(const std::string& key) const {
        for (const auto& [k, v] : object_) {
            if (k == key) {
                return &v;
            }
        }
        return nullptr;
    }

    // The value of a key every well-formed document of its kind has.
    const JsonValue& at(const std::string& key) const {
        const JsonValue* found = find(key);
        if (found == nullptr) throw JsonParseError("json: no '" + key + "' member");
        return *found;
    }

private:
    JsonType type_;
    bool bool_ = false;
    int64_t int_ = 0;
    double double_ = 0.0;
    std::string big_int_digits_;
    std::string string_;
    JsonArray array_;
    JsonObject object_;
};

// Parses `text` as a single JSON document. Throws JsonParseError on any
// malformed input (including trailing non-whitespace after the document).
JsonValue parse(const std::string& text);

// Returns `text` as a JSON string literal, surrounding double quotes
// included, escaped per RFC 8259 §7: `"` and `\` are backslash-escaped, the
// control characters U+0000..U+001F become `\b \f \n \r \t` or `\u00XX`
// (lowercase hex), and every other byte -- UTF-8 sequences included -- passes
// through unchanged, so a valid UTF-8 input stays valid UTF-8 JSON.
// `parse(json_quote(s)).as_string() == s` for every `s`.
std::string json_quote(std::string_view text);

}  // namespace natpy::frontend::json
