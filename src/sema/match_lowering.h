// match_lowering.h -- `match` written as the `if`/`else` chain it means (docs/03-semantics/pattern-matching.md §1).
//
// Runs between S4 and S5: which attributes a class pattern's positional sub-patterns test is known only once the classes
// are resolved, and from S5 on nothing sees a `match` or a pattern. The nodes it makes are ordinary Python, so narrowing,
// definite assignment and every later analysis judge them as code the user could have written; those S5 has to read
// as part of a pattern carry `kMatchField`.
#pragma once

#include <map>
#include <optional>
#include <string>

#include "../diagnostics/diagnostic.h"
#include "../frontend/ast.h"
#include "../frontend/outline.h"
#include "interface.h"

namespace natpy::sema {

// The field of a node made from a pattern, and what the node is there for.
inline constexpr const char* kMatchField = "__natpy_match";
namespace match_role {
inline constexpr const char* kClass = "class";          // a call: isinstance(subject, C)
inline constexpr const char* kValue = "value";          // a comparison: subject == value
inline constexpr const char* kPresent = "present";      // a comparison: subject is not None
inline constexpr const char* kSingleton = "singleton";  // a comparison: subject is None / True / False
inline constexpr const char* kLength = "length";        // a comparison: len(subject) == n, or >= n
inline constexpr const char* kMapping = "mapping";      // a comparison: len(subject) >= 0
inline constexpr const char* kKey = "key";              // a comparison: key in subject
inline constexpr const char* kElement = "element";      // a subscript of a sequence whose length was tested
inline constexpr const char* kItem = "item";            // a subscript of a mapping at a key that was found
inline constexpr const char* kPlace = "place";          // a walrus, always true: a value the pattern goes on testing
inline constexpr const char* kCapture = "capture";      // a walrus, always true: a name the pattern binds
inline constexpr const char* kSubject = "subject";      // the assignment of the subject to a local
}  // namespace match_role
// Of the `if` of a case: the local that holds the subject; "" when the subject is a tuple display taken apart.
inline constexpr const char* kMatchCaseField = "__natpy_match_case";
// Of the first of them.
inline constexpr const char* kMatchFirstField = "__natpy_match_first";
// On a test of a copy of the subject: the copy, and what it was read from (`self.shape`).
inline constexpr const char* kMatchCopyField = "__natpy_match_copy";
inline constexpr const char* kMatchOriginField = "__natpy_match_origin";
// Which values an unguarded case takes whole, space-separated: `None`, `True`, `False`, a named value (`Color.RED`), every
// instance of a class (`class:Circle`), every sequence of a length or longer (`items:2`, `items:2+`), every `mapping`.
inline constexpr const char* kMatchCoversField = "__natpy_match_covers";
// Of the name of a builtin that a pattern calls, whatever the module calls by that name.
inline constexpr const char* kMatchBuiltinField = "__natpy_match_builtin";

// `node`'s part in a pattern; "" for a node of the source.
std::string match_role_of(const natpy::frontend::AstNode& node);
// Whether `node` is a condition that only binds what a pattern reads or captures: it always holds, whatever the value.
bool binds_in_pattern(const natpy::frontend::AstNode& node);

// Whether `subscript` of a value of type `base` is a pattern's read of a builtin sequence whose length was tested: it finds
// its item without a check.
bool read_in_range(const natpy::frontend::AstNode& subscript, const std::optional<ResolvedType>& base);

// Whether `name` is a local that the lowering made for a value a pattern goes on testing, or for the subject.
bool is_pattern_place(const std::string& name);

// Rewrites every `match` of the module. False, with a diagnostic at the pattern, for one that Python rejects after parsing
// or that names an attribute its class lacks: the module's bodies are then no input for S5.
bool lower_match_statements(natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                            const std::map<std::string, ResolvedInterface>& imports,
                            natpy::diagnostics::DiagnosticSink& diagnostics);

// Spells the captures that the lowering renamed (pattern-matching.md §8) as the source does.
void restore_captured_names(std::string& message);

}  // namespace natpy::sema
