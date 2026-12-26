// noexcept_check_test.cpp -- unit tests of src/codegen/noexcept_check.{h,cpp}: what codegen's check finds in an
// emitted `noexcept` definition, and what it deliberately leaves to S5.7 (noexcept-inference.md §8).
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp), like the other unit
// tests; tests/cases/noexcept_inference.py and the whole battery cover real emitted code.

#include <optional>
#include <string>

#include "../../src/codegen/noexcept_check.h"
#include "test_check.h"

using natpy::codegen::noexcept_definition_violation;

namespace {

std::optional<std::string> check(const std::string& body) {
    return noexcept_definition_violation("int64_t f(int64_t a) noexcept {\n" + body + "\n}\n");
}

void test_throw_sources() {
    NATPY_CHECK_EQ(check("throw *NatPy::rt::natpy_make_ref<ValueError>(s);").value_or(""), std::string("throw"));
    NATPY_CHECK_EQ(check("if (a) throw;").value_or(""), std::string("throw"));
    NATPY_CHECK_EQ(check("std::rethrow_exception(e);").value_or(""), std::string("rethrow_exception"));
    NATPY_CHECK_EQ(check("NatPy::rt::natpy_throw_index_error(m);").value_or(""),
                   std::string("natpy_throw_index_error"));
    // The out-of-line raise helpers (`raise E(...)` / `assert`) are raises like `natpy_raise`.
    NATPY_CHECK_EQ(check("NatPy::rt::natpy_raise_lit<ValueError, str>(NatPy::rt::StaticStr{\"m\", 1, 1});").value_or(""),
                   std::string("natpy_raise_lit"));
    NATPY_CHECK_EQ(check("if (!(a > 0)) { NatPy::rt::natpy_raise_new<NatPy::rt::AssertionError>(m); }").value_or(""),
                   std::string("natpy_raise_new"));
    NATPY_CHECK_EQ(check("if (a) { NatPy::rt::natpy_raise_built<NatPy::rt::ValueError>([&]() { return NatPy::rt::natpy_exception_args(m + n); }); }")
                       .value_or(""),
                   std::string("natpy_raise_built"));
    NATPY_CHECK_EQ(check("NatPy::rt::natpy_raise_from<NatPy::rt::KeyError>([&]() { return NatPy::rt::natpy_exception_args(m); }, [&]() { return err; });")
                       .value_or(""),
                   std::string("natpy_raise_from"));
    NATPY_CHECK(!check("return a * 2;").has_value());
    // An identifier merely containing the keyword is no throw.
    NATPY_CHECK(!check("int64_t rethrow_count = nothrow_x; return rethrow_count;").has_value());
}

void test_division_helpers() {
    NATPY_CHECK(check("return NatPy::rt::natpy_ifloordiv(a, b);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_imod(a, INT64_C(0));").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_truediv(x, static_cast<double>(0.0));").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_ifloordiv(a, INT64_C(2));").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_imod(a, -INT64_C(3));").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_truediv(static_cast<double>(a), static_cast<double>(2.0));")
                     .has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_native_ifloordiv<int32_t>(f(a, b), 4);").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_imod(self->x < y ? a : b, INT64_C(7));").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_native_imod<uint64_t>(xs[f(a, b)], UINT64_C(5));").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_truediv(V{a, b}, 2e5);").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_truediv(a, ( .5E3 ) );").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_truediv(a, .0);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_truediv(a, 0e5);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_imod(a, 2 + b);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_imod(a, -);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_imod(a, 0u);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_imod();").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_imod(a, static_cast<b);").has_value());
    // The helper as a value, called who knows where.
    NATPY_CHECK(check("auto f = &NatPy::rt::natpy_imod;").has_value());
    // A shift count must be a non-negative literal.
    NATPY_CHECK(check("return NatPy::rt::natpy_native_shl(a, n);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_native_shr(a, -1);").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_native_shl(a, 0);").has_value());
}

void test_runtime_names() {
    // A user function named like a runtime helper is not one: helpers are always `rt::`-qualified.
    NATPY_CHECK(!check("return natpy_throw_it(a) + natpy_imod(a, b);").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_arith_floordiv(a, b);").has_value());
    NATPY_CHECK(!check("return NatPy::rt::natpy_arith_mod(a, INT64_C(4));").has_value());
    NATPY_CHECK(check("return NatPy::rt::natpy_arith_shl(a, n);").has_value());
    NATPY_CHECK(check("return xs->get(NatPy::rt::natpy_native_index(i));").has_value());
}

void test_skipped_regions() {
    // A try statement is judged by S5.7 as a whole, handlers included.
    NATPY_CHECK(!check("try {\n  return xs->at(3);\n} catch (...) {\n  throw;\n}\nreturn 0;").has_value());
    NATPY_CHECK(!check("try { g(); } catch (NatPy::rt::NatpyThrown& t) { throw; } catch (...) { throw; }").has_value());
    NATPY_CHECK(check("try { g(); } catch (...) {}\nthrow;").has_value());
    // A `finally` rethrows only what its skipped try block captured.
    NATPY_CHECK(!check("std::exception_ptr e0;\ntry { g(); } catch (...) { e0 = std::current_exception(); }\n"
                       "h();\nif (e0) std::rethrow_exception(e0);").has_value());
    NATPY_CHECK(check("std::exception_ptr e0 = other;\nif (e0) std::rethrow_exception(e0);").has_value());
    // An `except` dispatch re-raises only what its skipped try block threw (the carrier's or the translated
    // exception); a raise of anything else counts.
    const std::string dispatch =
        "NatPy::rt::NullableRef<NatPy::rt::Exception> __natpy_exc0;\ntry { g(); }\n"
        "catch (NatPy::rt::NatpyThrown& __natpy_thrown) { __natpy_exc0 = std::move(__natpy_thrown.exc); }\n"
        "catch (...) { __natpy_exc0 = NatPy::rt::natpy_translate_foreign(); }\n"
        "if (__natpy_exc0) {\n  if (NatPy::rt::natpy_isa<E>(__natpy_exc0.operator->())) { h(); }\n";
    NATPY_CHECK(!check(dispatch + "  else { NatPy::rt::natpy_reraise(__natpy_exc0); }\n}").has_value());
    NATPY_CHECK(!check(dispatch + "  else { NatPy::rt::natpy_reraise(__natpy_exc0, __natpy_signal0); }\n}").has_value());
    NATPY_CHECK(check(dispatch + "  else { NatPy::rt::natpy_reraise(other); }\n}").has_value());
    NATPY_CHECK(check(dispatch + "  else { NatPy::rt::natpy_raise(x); }\n}").has_value());
    // A lambda body runs when the closure is called, which S5.7 judges at the call.
    NATPY_CHECK(!check("auto f = [a]() -> int64_t { throw 1; };\nreturn 0;").has_value());
    NATPY_CHECK(!check("auto f = [=](int64_t x) mutable noexcept -> Ref<T> { throw 1; };").has_value());
    // An immediately invoked lambda runs here.
    NATPY_CHECK(check("auto q = [&]() { return NatPy::rt::natpy_ifloordiv(a, b); }();").has_value());
    NATPY_CHECK(check("auto q = [&] { throw 1; } ();").has_value());
    // A handler body runs when the block threw: anything but a bare rethrow there counts.
    NATPY_CHECK(check("try { g(); } catch (NatPy::rt::NatpyThrown& t) { NatPy::rt::natpy_raise(x); }").has_value());
    NATPY_CHECK(check("try { g(); } catch (...) { NatPy::rt::natpy_throw_value_error(m); }").has_value());
    // Neither is a `try` or `catch` that is no statement; an exception kept in no variable is not known afterwards.
    NATPY_CHECK(check("try x; throw 1;").has_value());
    NATPY_CHECK(check("try { g(); } catch x; throw 1;").has_value());
    NATPY_CHECK(check("try { g(); } catch (...) x; throw 1;").has_value());
    NATPY_CHECK(check("try { g(); } catches(1); throw 1;").has_value());
    NATPY_CHECK(check("try { g(); } catch (...) { e[0] = std::current_exception(); }\nstd::rethrow_exception(e[0]);")
                    .has_value());
    NATPY_CHECK(check("auto f = std::rethrow_exception;").has_value());
    NATPY_CHECK(check("std::rethrow_exception();").has_value());
    NATPY_CHECK(check("try { g(); } catch (...) { throw E(); }").has_value());
    // A subscript is not a lambda.
    NATPY_CHECK(check("int64_t v = xs[0];\nthrow;").has_value());
    NATPY_CHECK(check("return fns[0](NatPy::rt::natpy_throw_type_error(m));").has_value());
}

void test_literals_and_comments() {
    NATPY_CHECK(!check("auto s = u8\"throw { natpy_throw_x(\";\nreturn 0;").has_value());
    NATPY_CHECK(!check("auto s = R\"x(throw })x\";\nreturn 0;").has_value());
    NATPY_CHECK(!check("char c = '{';\n// throw\n/* natpy_throw_x */ return 1'000;").has_value());
    NATPY_CHECK(!check("#line 4 \"throw.py\"\nreturn a;").has_value());
    NATPY_CHECK(check("auto s = \"\\\"}\";\nthrow;").has_value());
    // The signature is not body code.
    NATPY_CHECK(!noexcept_definition_violation("void throw_it() noexcept {\n}\n").has_value());
}

void test_glue() {
    using natpy::codegen::noexcept_glue_violation;
    NATPY_CHECK(!noexcept_glue_violation("this->_storage.size()").has_value());
    NATPY_CHECK(!noexcept_glue_violation("this->_storage.clear();").has_value());
    NATPY_CHECK_EQ(noexcept_glue_violation("this->_storage.at(i)").value_or(""), std::string(".at()"));
    NATPY_CHECK_EQ(noexcept_glue_violation("x->value().size()").value_or(""), std::string(".value()"));
    NATPY_CHECK_EQ(noexcept_glue_violation("std::stoll(s)").value_or(""), std::string("stoll"));
    NATPY_CHECK_EQ(noexcept_glue_violation("NatPy::rt::natpy_unbox<int64_t>(o)").value_or(""),
                   std::string("natpy_unbox"));
    // An immediately invoked lambda runs here, so its body counts.
    NATPY_CHECK(noexcept_glue_violation("[&]() { throw 1; }()").has_value());
    // A field named like an accessor is not a call, and a try statement is the glue's own business.
    NATPY_CHECK(!noexcept_glue_violation("return this->value + at;").has_value());
    NATPY_CHECK(!noexcept_glue_violation("try { v.at(3); } catch (...) {}").has_value());
}

}  // namespace

int main() {
    test_throw_sources();
    test_division_helpers();
    test_runtime_names();
    test_skipped_regions();
    test_literals_and_comments();
    test_glue();
    return natpy::test::finish("noexcept_check_test");
}
