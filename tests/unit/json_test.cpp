// json_test.cpp -- unit tests of src/frontend/json.{h,cpp}: the writer-side `json_quote`, its round trip through the
// parser, and what the parser accepts and reports; and of AstNode::node and AstNode::field (src/frontend/ast.h).
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other
// unit tests; not part of tests/harness/run_tests.py, which drives whole `natpy` invocations over .py fixtures.

#include <cstdint>
#include <string>

#include "../../src/frontend/ast.h"
#include "../../src/frontend/json.h"
#include "test_check.h"

namespace {

// What `parse(text)` reports, without the position; "" when it accepts the text.
std::string parse_error(const std::string& text) {
    try {
        natpy::frontend::json::parse(text);
    } catch (const natpy::frontend::json::JsonParseError& e) {
        const std::string what = e.what();
        return what.substr(0, what.find(" at byte offset"));
    }
    return "";
}

}  // namespace

int main() {
    using natpy::frontend::json::json_quote;
    using natpy::frontend::json::parse;

    // Plain text is only wrapped in quotes.
    NATPY_CHECK_EQ(json_quote(""), "\"\"");
    NATPY_CHECK_EQ(json_quote("natpy_stdlib"), "\"natpy_stdlib\"");

    // The two characters that must be escaped, and the short control-character forms.
    NATPY_CHECK_EQ(json_quote("a\"b\\c"), "\"a\\\"b\\\\c\"");
    NATPY_CHECK_EQ(json_quote("\b\f\n\r\t"), "\"\\b\\f\\n\\r\\t\"");

    // Every other control character becomes \u00XX; DEL and '/' are not escaped.
    NATPY_CHECK_EQ(json_quote(std::string("\x01\x1f", 2)), "\"\\u0001\\u001f\"");
    NATPY_CHECK_EQ(json_quote(std::string("\0", 1)), "\"\\u0000\"");
    NATPY_CHECK_EQ(json_quote("\x7f/"), "\"\x7f/\"");

    // UTF-8 passes through byte for byte.
    NATPY_CHECK_EQ(json_quote("caf\xc3\xa9 \xe2\x82\xac"), "\"caf\xc3\xa9 \xe2\x82\xac\"");

    // Every byte value round-trips through the parser.
    {
        std::string all;
        for (int c = 0; c < 256; ++c) all.push_back(static_cast<char>(c));
        // Bytes >= 0x80 are not valid UTF-8 on their own, but the writer does not validate and the parser copies
        // them through, so the round trip holds for them too.
        const std::string quoted = json_quote(all);
        NATPY_CHECK_EQ(parse(quoted).as_string(), all);
    }

    // The quoted text is a complete JSON document inside an object.
    {
        const std::string document = "{" + json_quote("k\"ey") + ":" + json_quote("v\nal") + "}";
        const auto value = parse(document);
        const auto* found = value.find("k\"ey");
        NATPY_REQUIRE(found != nullptr);
        NATPY_CHECK_EQ(found->as_string(), "v\nal");
    }

    // Every shape a document may have, with whitespace wherever it may stand.
    {
        const auto value = parse(" { \"a\" : [ 1 , -2.5e+1 , 3E-1, 4e0 ] ,\r\n\t\"b\" : { } , \"c\":[ ],\"d\":true,\"e\":false,\"f\":null } ");
        const auto& numbers = value.at("a").as_array();
        NATPY_REQUIRE(numbers.size() == 4);
        NATPY_CHECK_EQ(numbers[0].as_int(), 1);
        NATPY_CHECK_EQ(numbers[1].as_double(), -25.0);
        NATPY_CHECK_EQ(numbers[2].as_double(), 0.3);
        NATPY_CHECK_EQ(numbers[3].as_double(), 4.0);
        NATPY_CHECK(value.at("b").as_object().empty());
        NATPY_CHECK(value.at("c").as_array().empty());
        NATPY_CHECK(value.at("d").as_bool());
        NATPY_CHECK(!value.at("e").as_bool());
        NATPY_CHECK(value.at("f").is_null());
        NATPY_CHECK(value.find("g") == nullptr);
        NATPY_CHECK(numbers[0].find("a") == nullptr);
        std::string error;
        try {
            value.at("g");
        } catch (const natpy::frontend::json::JsonParseError& e) {
            error = e.what();
        }
        NATPY_CHECK_EQ(error, "json: no 'g' member");
    }

    // An integer past int64_t keeps its digits beside the nearest double.
    NATPY_CHECK_EQ(parse("9223372036854775807").as_int(), INT64_MAX);
    NATPY_CHECK_EQ(parse("9223372036854775808").big_int_digits(), "9223372036854775808");
    NATPY_CHECK_EQ(parse("9223372036854775808").as_double(), 9223372036854775808.0);

    // Escapes: hex digits of either case, a surrogate pair, and a lone surrogate, which is a code point of its own.
    NATPY_CHECK_EQ(parse("\"\\/\\u00e9\\u00E9\"").as_string(), "/\xc3\xa9\xc3\xa9");
    NATPY_CHECK_EQ(parse("\"\\ud83d\\ude00\"").as_string(), "\xf0\x9f\x98\x80");
    NATPY_CHECK_EQ(parse("\"\\ud83d\"").as_string(), "\xed\xa0\xbd");
    NATPY_CHECK_EQ(parse("\"\\ud83d\\u0041\"").as_string(), "\xed\xa0\xbd" "A");
    NATPY_CHECK_EQ(parse("\"\\ud83d\\ue000\"").as_string(), "\xed\xa0\xbd\xee\x80\x80");

    // Malformed text.
    NATPY_CHECK_EQ(parse_error(""), "json: invalid number");
    NATPY_CHECK_EQ(parse_error("1 2"), "json: trailing content after JSON document");
    NATPY_CHECK_EQ(parse_error("{\"a\" 1}"), "json: expected ':'");
    NATPY_CHECK_EQ(parse_error("{a: 1}"), "json: expected '\"'");
    NATPY_CHECK_EQ(parse_error("{\"a\": 1"), "json: expected '}'");
    NATPY_CHECK_EQ(parse_error("[1 2]"), "json: expected ']'");
    NATPY_CHECK_EQ(parse_error("[1,"), "json: invalid number");
    NATPY_CHECK_EQ(parse_error("\"abc"), "json: unterminated string");
    NATPY_CHECK_EQ(parse_error("\"\\x\""), "json: invalid escape sequence");
    NATPY_CHECK_EQ(parse_error("\"\\"), "json: invalid escape sequence");
    NATPY_CHECK_EQ(parse_error("\"\\u12"), "json: invalid \\u escape (4 hex digits required)");
    NATPY_CHECK_EQ(parse_error("\"\\u12g4\""), "json: invalid \\u escape (4 hex digits required)");
    NATPY_CHECK_EQ(parse_error("tru"), "json: invalid literal (expected 'true')");
    NATPY_CHECK_EQ(parse_error("fals"), "json: invalid literal (expected 'false')");
    NATPY_CHECK_EQ(parse_error("nul"), "json: invalid literal (expected 'null')");
    NATPY_CHECK_EQ(parse_error("-"), "json: invalid number");
    NATPY_CHECK_EQ(parse_error("1."), "json: invalid number (digits required after '.')");
    NATPY_CHECK_EQ(parse_error("1e+"), "json: invalid number (digits required in exponent)");

    // AstNode::node and AstNode::field: the child itself, or an error naming the field a wrongly built tree lacks.
    {
        using namespace natpy::frontend;
        AstNode expr("Expr", {});
        expr.set_field("value", AstValue(std::make_unique<AstNode>("Name", natpy::diagnostics::SourceSpan{})));
        NATPY_CHECK(&expr.node("value") == expr.child("value"));
        std::string error;
        try {
            expr.node("test");
        } catch (const AstBuildError& e) {
            error = e.what();
        }
        NATPY_CHECK_EQ(error, "Expr without its 'test' node");
        NATPY_CHECK(&expr.field("value").as_node() == expr.child("value"));
        try {
            expr.field("test");
        } catch (const AstBuildError& e) {
            error = e.what();
        }
        NATPY_CHECK_EQ(error, "Expr without its 'test' field");
    }

    return natpy::test::finish("json_test");
}
