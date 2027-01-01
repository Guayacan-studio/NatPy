// cpp_text.h -- small scans over C++ text codegen has already rendered.
#pragma once

#include <set>
#include <string>

namespace natpy::codegen {

// `code` with comments and the contents of string, raw string and character literals blanked (newlines kept), so
// braces, brackets and identifiers inside them are not seen. Same length as `code`, so an index into the result is
// one into `code`. A `'` after a digit is a digit separator, not a literal.
std::string blank_comments_and_literals(std::string code);
// The same with every preprocessor line blanked too, the lines it continues on included.
std::string blank_all_but_code(const std::string& code);

// `text`, a rendered C++ expression, with the capture-default (`[&]` -> `[]`, `[=, x = e]` -> `[x = e]`) of every
// lambda that is outside every lambda body. C++ allows a capture-default only on a lambda whose innermost enclosing
// scope is a block scope, so such an expression can stand where there is none (a default argument in a header).
// A lambda inside another's body is in that body's block scope and keeps its capture-default, which it may need to
// read the outer lambda's locals (an evaluation-order lambda in a comprehension's element reading its loop variable).
std::string strip_capture_default(std::string text);

// Whether `text` has a `co_await` where C++ takes none, in the body of a lambda that is no coroutine, or among the values of
// a braced list, where MSVC's compiler crashes if they have destructors.
bool awaits_out_of_place(const std::string& text);

// Rewrites every use of `this` in `text`, a rendered closure body, to go through `handle`, a captured `Ref` to the
// same object. Returns whether there was one.
bool retarget_this(std::string& text, const std::string& handle);

// `text`, a whole generated file, with `NatPy::m::` written `m::` for each `m` of `names` where it stands inside
// `namespace NatPy`, which finds the same namespace there. Preprocessor lines, literals and comments keep theirs. Several blank
// lines in a row become one.
std::string shorten_module_names(const std::string& text, const std::set<std::string>& names);

// `text`, a whole generated file, without the parentheses that group nothing: around an argument, an initializer, a
// returned value, an operand of `&&` or `||` that binds tighter, or the object of a member access.
std::string drop_redundant_parens(const std::string& text);

// `raw` between marks that drop_redundant_parens removes: text it must not touch, since it only knows how codegen
// writes an expression.
std::string marked_glue(const std::string& raw);

// `text` with every use of `this` written as one of the local `object`.
std::string with_this(const std::string& text, const std::string& object);

// Backslash-escapes `\` and `"` for a path spelled inside a `#line N "..."`
// directive's string literal -- matters for Windows paths (`C:\foo\bar.py`).
std::string escape_line_directive_path(const std::string& path);

// Placed at the end of a whole function/method/constructor/property-accessor
// body's rendered text (never after a nested if/for/while/try block, which
// stays inside the same body and is followed by the next Python statement's
// own #line directive). A later call to resolve_line_directive_resets
// rewrites every occurrence into a real `#line <n> "<generated_filename>"`
// directive once the position within the fully-assembled output is known --
// emitting the reset directly at render time isn't possible, since the text
// is still sitting in a per-function buffer, concatenated into the final
// file (with unknown preceding line count) only later.
extern const char* const kLineDirectiveResetSentinel;

// Second pass over fully-assembled generated text: replaces every reset
// sentinel with a real `#line <n> "<generated_filename>"` directive naming
// the line immediately following it, so debugger/backtrace attribution
// returns to the generated file for the boilerplate between one spliced
// Python-attributed body and the next. A directive that says what the compiler counts to anyway is left out, and one that
// stays in its file names only the line.
std::string resolve_line_directive_resets(const std::string& content, const std::string& generated_filename);

}  // namespace natpy::codegen
