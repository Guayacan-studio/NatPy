// json_test.cpp -- unit tests of src/frontend/json.{h,cpp}: the writer-side `json_quote` and its round trip through
// the parser; and of AstNode::node (src/frontend/ast.h).
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other
// unit tests; not part of tests/harness/run_tests.py, which drives whole `natpy` invocations over .py fixtures.

#include <string>

#include "../../src/frontend/ast.h"
#include "../../src/frontend/json.h"
#include "test_check.h"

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

    // AstNode::node: the child itself, or an error naming the field a wrongly built tree lacks.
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
    }

    return natpy::test::finish("json_test");
}
