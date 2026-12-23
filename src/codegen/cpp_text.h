// cpp_text.h -- small scans over C++ text codegen has already rendered.
#pragma once

#include <set>
#include <string>

namespace natpy::codegen {

// `code` with comments and the contents of string, raw string and character literals blanked (newlines kept), so
// braces, brackets and identifiers inside them are not seen. Same length as `code`, so an index into the result is
// one into `code`. A `'` after a digit is a digit separator, not a literal.
std::string blank_comments_and_literals(std::string code);

// `text`, a rendered C++ expression, with the capture-default (`[&]` -> `[]`, `[=, x = e]` -> `[x = e]`) of every
// lambda that is outside every lambda body. C++ allows a capture-default only on a lambda whose innermost enclosing
// scope is a block scope, so such an expression can stand where there is none (a default argument in a header).
// A lambda inside another's body is in that body's block scope and keeps its capture-default, which it may need to
// read the outer lambda's locals (an evaluation-order lambda in a comprehension's element reading its loop variable).
std::string strip_capture_default(std::string text);

// Rewrites every use of `this` in `text`, a rendered closure body, to go through `handle`, a captured `Ref` to the
// same object. Returns whether there was one.
bool retarget_this(std::string& text, const std::string& handle);

// `text`, a whole generated file, with `NatPy::m::` written `m::` for each `m` of `names` where it stands inside
// `namespace NatPy`, which finds the same namespace there. Preprocessor lines, literals and comments keep theirs. Several blank
// lines in a row become one.
std::string shorten_module_names(const std::string& text, const std::set<std::string>& names);

// `text` with every use of `this` written as one of the local `object`.
std::string with_this(const std::string& text, const std::string& object);

// Whether `text` only names an object through variables and members (`x`, `this->a.b`, `__held.value()`,
// `std::get<0>(x)`), so that a reference to it is no more short-lived than what it names.
bool is_name_path(const std::string& text);

}  // namespace natpy::codegen
