// cpp_text_test.cpp -- unit tests of src/codegen/cpp_text.{h,cpp}: blanking comments and literals, which lambdas
// of a rendered expression lose their capture-default, and sending a closure body's `this` through a handle.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other unit
// tests; tests/cases/module_init_comprehension_captures.py covers real emitted code.

#include <string>

#include "../../src/codegen/cpp_text.h"
#include "test_check.h"

using natpy::codegen::blank_comments_and_literals;
using natpy::codegen::retarget_this;
using natpy::codegen::strip_capture_default;

namespace {

void test_blanking() {
    NATPY_CHECK_EQ(blank_comments_and_literals("f(\"{[\") + 'x'"), std::string("f(\"  \") + ' '"));
    NATPY_CHECK_EQ(blank_comments_and_literals("a /* { */ b // }\nc"), std::string("a         b     \nc"));
    NATPY_CHECK_EQ(blank_comments_and_literals("R\"d(\")d\" + 1"), std::string("R\"     \" + 1"));
    // A digit separator opens no literal; an encoding prefix does.
    NATPY_CHECK_EQ(blank_comments_and_literals("1'000 + u8'{'"), std::string("1'000 + u8' '"));
    NATPY_CHECK_EQ(blank_comments_and_literals("\"a\\\"{\" + b"), std::string("\"    \" + b"));
    for (const char* prefix : {"u8", "u", "U", "L"}) {
        NATPY_CHECK_EQ(blank_comments_and_literals(prefix + std::string("'{' + ") + prefix + "R\"(})\""),
                       prefix + std::string("' ' + ") + prefix + "R\"   \"");
    }
    NATPY_CHECK_EQ(blank_comments_and_literals("'{' + MACRO_R\"{\""), std::string("' ' + MACRO_R\" \""));
    // What the text ends inside of is blank to the end.
    NATPY_CHECK_EQ(blank_comments_and_literals("a /* {\n{"), std::string("a     \n "));
    NATPY_CHECK_EQ(blank_comments_and_literals("a // {"), std::string("a     "));
    NATPY_CHECK_EQ(blank_comments_and_literals("\"{"), std::string("\" "));
    NATPY_CHECK_EQ(blank_comments_and_literals("\"{\\"), std::string("\"  "));
    NATPY_CHECK_EQ(blank_comments_and_literals("R\"{"), std::string("R\"{"));
    NATPY_CHECK_EQ(blank_comments_and_literals("R\"({"), std::string("R\" {"));
}

void test_directives_are_not_code() {
    using natpy::codegen::blank_all_but_code;
    NATPY_CHECK_EQ(blank_all_but_code("a {\n  #if X {\nb } // }\n\n#define Y \\\n  { \\\n  {\nc"),
                   std::string("a {\n         \nb }     \n\n           \n     \n   \nc"));
    NATPY_CHECK_EQ(blank_all_but_code("#line 3 \"x.py\""), std::string("              "));
}

void test_outermost_lambdas_lose_the_default() {
    NATPY_CHECK_EQ(strip_capture_default("[&] { return 1; }()"), std::string("[] { return 1; }()"));
    NATPY_CHECK_EQ(strip_capture_default("[=](auto n) { return n; }"), std::string("[](auto n) { return n; }"));
    NATPY_CHECK_EQ(strip_capture_default("[&] { return 1; }() + [ & ] { return 2; }()"),
                   std::string("[] { return 1; }() + [] { return 2; }()"));
    // A `functools.partial` closure keeps its init-captures.
    NATPY_CHECK_EQ(strip_capture_default("[=, __p0 = f(1)](auto p) { return g(__p0, p); }"),
                   std::string("[__p0 = f(1)](auto p) { return g(__p0, p); }"));
    // An explicit by-reference capture is not a capture-default.
    NATPY_CHECK_EQ(strip_capture_default("[&x] { return x; }()"), std::string("[&x] { return x; }()"));
}

void test_awaits_out_of_place() {
    using natpy::codegen::awaits_out_of_place;
    const std::string coroutine = "[&](NatPy::rt::CoroStart) -> NatPy::rt::CoroutineImpl<int64_t> { co_return ";
    NATPY_CHECK(!awaits_out_of_place("f([&] { return 1; }())"));
    NATPY_CHECK(!awaits_out_of_place("(co_await f()) + [&] { return 1; }()"));
    NATPY_CHECK(awaits_out_of_place("1 + [&] { if (x) { return (co_await f()); } return 0; }()"));
    NATPY_CHECK(!awaits_out_of_place("(co_await " + coroutine + "(co_await f()); }(s))"));
    NATPY_CHECK(!awaits_out_of_place(coroutine + "[&] { return 1; }() + (co_await f()); }"));
    NATPY_CHECK(awaits_out_of_place("[&] { return (co_await " + coroutine + "1; }(s)); }()"));
    NATPY_CHECK(awaits_out_of_place("[x = T{1}, y = xs[0]](auto p) { return (co_await f(p)); }"));
    // The values of a list; not a block of a coroutine.
    NATPY_CHECK(awaits_out_of_place("T{(co_await f())}"));
    NATPY_CHECK(awaits_out_of_place("g({{\"k\", 1}, {\"l\", (co_await f())}})"));
    NATPY_CHECK(awaits_out_of_place("b->plus(1, {.c = (co_await f())})"));
    NATPY_CHECK(!awaits_out_of_place("g({1, 2}, (co_await f()))"));
    NATPY_CHECK(!awaits_out_of_place("{ (co_await f()); }"));
    NATPY_CHECK(!awaits_out_of_place(coroutine + "0; if (x) { (co_await f()); } else { (co_await g()); } { (co_await h()); } }(s)"));
    // The arguments of a lambda called in place, and text, are outside its body.
    NATPY_CHECK(!awaits_out_of_place("[&](int64_t a) { return T{a}; }((co_await f()))"));
    NATPY_CHECK(!awaits_out_of_place("(co_await f()) + [&] { return \"co_await \"; }()"));
}

void test_nested_lambdas_keep_the_default() {
    NATPY_CHECK_EQ(
        strip_capture_default("f([&] { for (int i = 0; i < 3; ++i) g([&]() -> auto { return i; }()); return 0; }())"),
        std::string("f([] { for (int i = 0; i < 3; ++i) g([&]() -> auto { return i; }()); return 0; }())"));
    NATPY_CHECK_EQ(strip_capture_default("[=](auto n) { return [&] { return [=] { return n; }(); }(); }"),
                   std::string("[](auto n) { return [&] { return [=] { return n; }(); }(); }"));
    // An init-capture's initializer is evaluated outside the lambda, so a lambda in it loses its default too; the
    // braces of a braced initializer there do not open the body.
    NATPY_CHECK_EQ(strip_capture_default("[=, a = h([&] { return [&] { return 1; }(); }())](auto p) { return [&] { "
                                         "return p + a; }(); }"),
                   std::string("[a = h([] { return [&] { return 1; }(); }())](auto p) { return [&] { return p + a; "
                               "}(); }"));
    NATPY_CHECK_EQ(strip_capture_default("[x = T{1}](auto p) { return [&] { return p; }(); }"),
                   std::string("[x = T{1}](auto p) { return [&] { return p; }(); }"));
    // Braces that open no lambda body (a block, an array initializer) do not end the enclosing body.
    NATPY_CHECK_EQ(strip_capture_default("[]() -> R { static const uint8_t d[] = {1, 2}; { } return [&] { return "
                                         "d[0]; }(); }()"),
                   std::string("[]() -> R { static const uint8_t d[] = {1, 2}; { } return [&] { return d[0]; }(); }()"));
}

void test_brackets_that_open_no_lambda() {
    NATPY_CHECK_EQ(strip_capture_default("a[0] + b()[1] + c.operator[](2) + \"s\"[0]"),
                   std::string("a[0] + b()[1] + c.operator[](2) + \"s\"[0]"));
    NATPY_CHECK_EQ(strip_capture_default("m[0][&x] + 'c'[&x] + co[&x]"), std::string("m[0][&x] + 'c'[&x] + co[&x]"));
    for (const char* keyword : {"return ", "co_return ", "co_yield ", "throw "}) {
        NATPY_CHECK_EQ(strip_capture_default(keyword + std::string("[&] { return 1; }()")),
                       keyword + std::string("[] { return 1; }()"));
    }
    // Brackets that close nothing, and a lambda the text ends inside of.
    NATPY_CHECK_EQ(strip_capture_default(") } [&] { return 1; }()"), std::string(") } [] { return 1; }()"));
    NATPY_CHECK_EQ(strip_capture_default("f(["), std::string("f(["));
    NATPY_CHECK_EQ(strip_capture_default("f([&"), std::string("f([&"));
    NATPY_CHECK_EQ(strip_capture_default("x > [&] { return 1; }()"), std::string("x > [] { return 1; }()"));
}

void test_literals_and_comments_are_not_code() {
    NATPY_CHECK_EQ(strip_capture_default("s(\"[&] {\") + [&] { return '}'; }()"),
                   std::string("s(\"[&] {\") + [] { return '}'; }()"));
    NATPY_CHECK_EQ(strip_capture_default("R\"d(}[&]{)d\" + [&] { return 1'000; }() + [&] { return 2; }()"),
                   std::string("R\"d(}[&]{)d\" + [] { return 1'000; }() + [] { return 2; }()"));
    NATPY_CHECK_EQ(strip_capture_default("/* { [&] */ [&] { // it's }\n return [&] { return 0; }(); }()"),
                   std::string("/* { [&] */ [] { // it's }\n return [&] { return 0; }(); }()"));
}

void test_retarget_this() {
    std::string text = "return this->x + f(NatPy::rt::natpy_self_ref(this), g(this));";
    NATPY_CHECK(retarget_this(text, "s"));
    NATPY_CHECK_EQ(text, std::string("return s->x + f(s, g(s.get()));"));
    // An inner closure captures its handle from the outer one's.
    text = "return [=, s = NatPy::rt::natpy_self_ref(this)]() { return s->x; };";
    NATPY_CHECK(retarget_this(text, "s"));
    NATPY_CHECK_EQ(text, std::string("return [=, s = s]() { return s->x; };"));
    text = "this_ + x.this1 + athis + s(\"this->x\") /* this */ + R\"(this)\"";
    const std::string unchanged = text;
    NATPY_CHECK(!retarget_this(text, "s"));
    NATPY_CHECK_EQ(text, unchanged);
    text = "this";
    NATPY_CHECK(retarget_this(text, "s"));
    NATPY_CHECK_EQ(text, std::string("s.get()"));
}

void test_redundant_parens() {
    auto dropped = [](const std::string& before, const std::string& after) {
        NATPY_CHECK_EQ(natpy::codegen::drop_redundant_parens(before), after);
    };
    dropped("return (a ? b : c);", "return a ? b : c;");
    dropped("bool ok = (a < b) && (!(x > 1.0));", "bool ok = a < b && !(x > 1.0);");
    dropped("if ((i < n) && (p(i) || (c == t(\"_\"))))", "if (i < n && (p(i) || c == t(\"_\")))");
    dropped("f((x * y), (f<A, B>(z) == 1))", "f(x * y, f<A, B>(z) == 1)");
    dropped("g((m::text(lines)).get())", "g(m::text(lines).get())");
    dropped("co_return (a + b);", "co_return a + b;");
    dropped("x =\n(a + b);", "x =\n(a + b);");
    dropped("f(\n(a + b));", "f(\na + b);");
    dropped("f((p->q > r), (a->operator()(b) + 1));", "f(p->q > r, a->operator()(b) + 1);");
    dropped("f((a < (b)))) * c", "f(a < (b))) * c");
    dropped(") f((a + b));", ") f(a + b);");
    dropped("while (!(ok(x)) || (a && b))", "while (!ok(x) || (a && b))");
    dropped("int64_t n = ((a + b));", "int64_t n = a + b;");
    dropped("this->s = (t + \"x, y\"_s);", "this->s = t + \"x, y\"_s;");
    dropped("x = (f<p->q>(z) && y);", "x = f<p->q>(z) && y;");
    dropped("x = (f()<g);", "x = f()<g;");
    dropped("x = (operator);", "x = operator;");
    dropped("x;\nreturn (a);", "x;\nreturn a;");
    for (const char* kept : {
             "f((a; b))", "x = (a ==);", "x = (a<b);", "f((<a, b))",
             "f((a, b))", "(void)(x);", "((void)(f(x)), 3)", "x = (a + b) * c;", "if (!(a == b))", "T v((U(y)));",
             "auto s = \"( (a) )\"; // (a) (b)", "return (a = b);", "x = (a & b) == c;", "a && (b || c)", "a || (b && c)",
             "#define M(x) f((x))", "(*p).x", "f((a > b) ? c : d) * (e)", "T (*)(int)", "return ([&] { return 1; }());",
             "((a ? b : c) ? d : e)", "x = (-a).b();", "return (args && ...);", "return a->operator==(b);", "a.operator!(b);",
             "f(())", "(a; b)", "x = (a\n+ b);", "f((my_operator + b) * c)", "f((operators(1) + b) * c)", "f((operator+ b))",
             "f((a <b))", "x = (a +(b));", "x = (a +b);", "x = (a +", "co_return (a, b);",
             "(a) (b)", "!(a + b)", "return (a) + b;", "f((p->q > r) * s)",
             "return !(a->operator<(b) || a->same(b));", "c && (a->operator<<(b) || d)", "x = (a < b;",
         }) {
        if (std::string(kept) == "f((a > b) ? c : d) * (e)") {
            dropped(kept, "f(a > b ? c : d) * (e)");
            continue;
        }
        dropped(kept, kept);
    }
    using natpy::codegen::marked_glue;
    dropped("x = " + marked_glue("c && (a||b)") + ";", "x = c && (a||b);");
    dropped("return (" + marked_glue("f((a), (b))") + ");", "return f((a), (b));");
    dropped("return (" + marked_glue("a, b") + ") + c;", "return (a, b) + c;");
    dropped("f((" + marked_glue("a, b") + "), (c));", "f((a, b), c);");
}

void test_line_directives() {
    const std::string reset = natpy::codegen::kLineDirectiveResetSentinel;
    const std::string text = "a\n#line 7 \"m.py\"\nb\n#line 8 \"m.py\"\nc\nd\n#line 9 \"m.py\"\ne\n" + reset + "}\nf\n";
    NATPY_CHECK_EQ(natpy::codegen::resolve_line_directive_resets(text, "m/__init__.cpp"),
                   std::string("a\n#line 7 \"m.py\"\nb\nc\nd\n#line 9\ne\n#line 9 \"m/__init__.cpp\"\n}\nf\n"));
}

void test_line_directive_forms() {
    using natpy::codegen::escape_line_directive_path;
    using natpy::codegen::resolve_line_directive_resets;
    NATPY_CHECK_EQ(escape_line_directive_path("C:\\a \"b\".py"), std::string("C:\\\\a \\\"b\\\".py"));
    // Glue's own `#line 5`, which names no file, is a line like any other; the last line may have no end.
    NATPY_CHECK_EQ(resolve_line_directive_resets("a\n#line 5\nb", "m.cpp"), std::string("a\n#line 5\nb"));
}

void test_this_as_a_local() {
    using natpy::codegen::with_this;
    NATPY_CHECK_EQ(with_this("(*this)[0] + this->x + f(this) + g(*this) + h<T>(*this) + g((*this)) + this", "o"),
                   std::string("o[0] + o.x + f(&o) + g(o) + h<T>(o) + g(o) + &o"));
    NATPY_CHECK_EQ(with_this("(*this_) + athis + this1 + (*this + 1) + [] {}(*this)", "o"),
                   std::string("(*this_) + athis + this1 + (o + 1) + [] {}(o)"));
    NATPY_CHECK_EQ(with_this("this->a", "o"), std::string("o.a"));
    NATPY_CHECK_EQ(with_this("*this", "o"), std::string("o"));
    NATPY_CHECK_EQ(with_this("a**this", "o"), std::string("a*o"));
}

void test_module_names() {
    using natpy::codegen::shorten_module_names;
    const std::string text =
        "NatPy::m::a();\n\n\n\nnamespace NatPy::k {\n"
        "NatPy::m::a(NatPy::other::b, x::NatPy::m::c, MyNatPy::m::d, NatPy::m, \"NatPy::m::e\");\n"
        "#define X NatPy::m::a \\\n  NatPy::m::b\nNatPy::m::c();\n}  // namespace NatPy::k\nNatPy::m::a();";
    NATPY_CHECK_EQ(shorten_module_names(text, {"m"}),
                   std::string("NatPy::m::a();\n\nnamespace NatPy::k {\n"
                               "m::a(NatPy::other::b, x::NatPy::m::c, MyNatPy::m::d, NatPy::m, \"NatPy::m::e\");\n"
                               "#define X NatPy::m::a \\\n  NatPy::m::b\nm::c();\n}  // namespace NatPy::k\nNatPy::m::a();"));
}

}  // namespace

int main() {
    test_line_directive_forms();
    test_this_as_a_local();
    test_module_names();
    test_redundant_parens();
    test_line_directives();
    test_blanking();
    test_directives_are_not_code();
    test_outermost_lambdas_lose_the_default();
    test_awaits_out_of_place();
    test_nested_lambdas_keep_the_default();
    test_brackets_that_open_no_lambda();
    test_literals_and_comments_are_not_code();
    test_retarget_this();
    return natpy::test::finish("cpp_text_test");
}
