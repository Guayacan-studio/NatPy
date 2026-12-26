// queries.h -- questions about syntax and types that may be missing: an absent node or an unknown type answers no.
#pragma once

#include <algorithm>
#include <initializer_list>
#include <optional>
#include <string>
#include <string_view>

#include "../frontend/ast.h"
#include "../sema/types.h"

namespace natpy::analysis {

// --- Syntax: `n` may be nullptr ---
inline bool is_kind(const frontend::AstNode* n, std::string_view kind) {
    return n != nullptr && n->kind() == kind;
}
inline std::string kind_of(const frontend::AstNode* n) {
    return n != nullptr ? n->kind() : std::string();
}

// The name a `Name` node reads or binds; "" for any other node.
inline std::string name_read(const frontend::AstNode* n) {
    return is_kind(n, "Name") ? n->string_field("id").value_or("") : std::string();
}
inline bool is_name(const frontend::AstNode* n, std::string_view name) {
    return is_kind(n, "Name") && n->string_field("id").value_or("") == name;
}

// --- Types ---
// The type of a generator is its items' type, marked (ResolvedType::is_generator): it is of none of the classes asked for.
// `id` is the language's own type `name`, which belongs to no module (`int`, `tuple`, `object`, `Callable`).
inline bool is_core_type(const sema::TypeId& id, std::string_view name) {
    return id.module.empty() && id.name == name;
}
inline bool is_core_type(const std::optional<sema::ResolvedType>& t, std::string_view name) {
    return t.has_value() && !t->is_generator && is_core_type(t->id, name);
}
// `t` is the class `name` of `module`.
inline bool is_class(const std::optional<sema::ResolvedType>& t, std::string_view module, std::string_view name) {
    return t.has_value() && !t->is_generator && t->id.module == module && t->id.name == name;
}
inline bool is_value(const std::optional<sema::ResolvedType>& t) {
    return t.has_value() && t->category == sema::TypeCategory::Value;
}
inline bool is_none(const std::optional<sema::ResolvedType>& t) {
    return t.has_value() && t->is_none_marker;
}
inline bool is_nullable(const std::optional<sema::ResolvedType>& t) {
    return t.has_value() && t->nullable;
}
inline bool is_type_param(const std::optional<sema::ResolvedType>& t) {
    return t.has_value() && t->is_type_param;
}
// `id` is one of the language's own types `names` (`int`, `list`, `_VarTuple`), as spelled in an annotation or as declared
// in `builtins`.
inline bool is_builtin_named(const sema::TypeId& id, std::initializer_list<std::string_view> names) {
    return (id.module.empty() || id.module == "builtins") &&
           std::find(names.begin(), names.end(), id.name) != names.end();
}
// `t` is one of the builtin types `names`, or that or None.
inline bool is_builtin(const std::optional<sema::ResolvedType>& t, std::initializer_list<std::string_view> names) {
    return t.has_value() && !t->is_generator && !t->is_type_param && is_builtin_named(t->id, names);
}
// `t` is one of the builtin types `names`, and never None.
inline bool is_builtin_value(const std::optional<sema::ResolvedType>& t,
                             std::initializer_list<std::string_view> names) {
    return is_builtin(t, names) && !t->nullable;
}
// `t` is named `name`, whichever module declares it.
inline bool is_named(const std::optional<sema::ResolvedType>& t, std::string_view name) {
    return t.has_value() && !t->is_generator && t->id.name == name;
}
inline bool is_generator(const std::optional<sema::ResolvedType>& t) {
    return t.has_value() && t->is_generator;
}

// --- Stores ---
// Calls `visit` with each name, attribute and subscript the assignment or `for` target `t` stores to, left to right.
template <typename Visit>
void for_each_stored(const frontend::AstNode& t, Visit&& visit) {
    if (t.kind() == "Tuple" || t.kind() == "List") {
        for (const frontend::AstNode& e : t.nodes("elts")) for_each_stored(e, visit);
    } else if (t.kind() == "Starred") {
        for_each_stored(t.node("value"), visit);
    } else {
        visit(t);
    }
}

}  // namespace natpy::analysis
