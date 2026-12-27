// invariants_test.cpp -- unit test of src/codegen/invariants.h: a promise kept gives the value itself, a broken one an
// internal error that says what codegen has not, with the name when there is one.
//
// Registered directly as its own SCons-built/run executable (builder/scons_main.py, test_cpp): no program breaks
// these promises, so only a direct call reaches the failures.

#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

#include "../../src/codegen/invariants.h"
#include "test_check.h"

using natpy::codegen::broken_invariant;
using natpy::codegen::required;
using natpy::codegen::required_entry;
using natpy::codegen::required_value;

namespace {

// Of the types codegen itself uses: coverage counts only the instantiations natpy has.
using Operators = std::map<std::string, std::string>;
const std::string key = "Add";

template <typename Read>
std::string error_of(Read read) {
    try {
        read();
    } catch (const std::logic_error& e) {
        return e.what();
    }
    return "no error";
}

void test_kept_promises_give_the_value_itself() {
    const int seven = 7;
    const std::optional<int> held = 8;
    const std::vector<int> items = {1, 2};
    const Operators table = {{key, "+"}};
    NATPY_CHECK(&required(&seven, "number") == &seven);
    NATPY_CHECK(&required(held, "number") == &*held);
    NATPY_CHECK(&required_entry(items.begin() + 1, items.end(), "item") == &items[1]);
    NATPY_CHECK(&required_value(table, key, "C++ operator for", key) == &table.at(key));
}

void test_broken_promises_name_what_is_missing() {
    const int* const nothing = nullptr;
    const std::optional<int> empty;
    const std::vector<int> items;
    const Operators table;
    NATPY_CHECK_EQ(error_of([] { broken_invariant("place"); }), std::string("internal error: codegen has no place"));
    NATPY_CHECK_EQ(error_of([&] { required(nothing, "class", "C"); }),
                   std::string("internal error: codegen has no class C"));
    NATPY_CHECK_EQ(error_of([&] { required(empty, "type of a slice"); }),
                   std::string("internal error: codegen has no type of a slice"));
    NATPY_CHECK_EQ(error_of([&] { required_entry(items.begin(), items.end(), "enum member", "RED"); }),
                   std::string("internal error: codegen has no enum member RED"));
    NATPY_CHECK_EQ(error_of([&] { required_value(table, key, "C++ operator for", key); }),
                   std::string("internal error: codegen has no C++ operator for Add"));
}

}  // namespace

int main() {
    test_kept_promises_give_the_value_itself();
    test_broken_promises_name_what_is_missing();
    return natpy::test::finish("invariants_test");
}
