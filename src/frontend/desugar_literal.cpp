#include "desugar_literal.h"

#include <memory>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace natpy::frontend {

namespace {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::Stage;

AstValue node_value(AstNode n) { return AstValue(std::make_unique<AstNode>(std::move(n))); }

AstNode name_node(const std::string& id, const AstNode& at) {
    AstNode n("Name", at.span());
    n.set_field("id", AstValue(id));
    n.set_field("ctx", node_value(AstNode("Load", at.span())));
    return n;
}

// The names `Literal` goes by in a module: what `from typing import Literal` binds, and the modules it may be read from.
struct LiteralNames {
    std::set<std::string> names;
    std::set<std::string> modules;
};

LiteralNames literal_names(const AstNode& module_ast) {
    LiteralNames out;
    auto is_typing = [](const std::string& m) { return m == "typing" || m == "typing_extensions"; };
    for (const AstNode& stmt : module_ast.nodes("body")) {
        const bool from = stmt.kind() == "ImportFrom" && is_typing(stmt.string_field("module").value_or(""));
        if (!from && stmt.kind() != "Import") continue;
        for (const AstNode& alias : stmt.nodes("names")) {
            const std::string name = alias.string_field("name").value_or("");
            const std::string local = alias.string_field("asname").value_or(name);
            if (from && name == "Literal") out.names.insert(local);
            if (!from && is_typing(name)) out.modules.insert(local);
        }
    }
    return out;
}

bool is_literal_form(const AstNode& n, const LiteralNames& literal) {
    if (n.kind() != "Subscript") return false;
    const AstNode& base = n.node("value");
    if (base.kind() == "Name") return literal.names.count(base.string_field("id").value_or("")) != 0;
    if (base.string_field("attr") != "Literal") return false;  // only an attribute has an `attr`
    return literal.modules.count(base.node("value").string_field("id").value_or("")) != 0;
}

// The name of the type of one listed value: a constant's builtin, or the enum of `Color.RED`.
std::string type_name_of(const AstNode& value) {
    if (value.kind() == "Attribute") return value.node("value").string_field("id").value_or("");
    const AstNode& leaf = value.kind() == "UnaryOp" ? value.node("operand") : value;
    const AstValue* v = leaf.get("value");
    if (leaf.kind() != "Constant") return "";
    return v->is_bool() ? "bool" : v->is_int() ? "int" : v->is_string() ? "str" : v->is_bytes() ? "bytes" : "";
}

std::optional<AstNode> type_of_literal(const AstNode& form, DiagnosticSink& diagnostics) {
    const AstNode& slice = form.node("slice");
    std::vector<const AstNode*> values;
    if (slice.kind() == "Tuple") {
        for (const AstNode& v : slice.nodes("elts")) {
            values.push_back(&v);
        }
    } else {
        values.push_back(&slice);
    }
    if (values.empty()) {
        diagnostics.emplace_back(Severity::Error, Stage::Outline, "an empty 'Literal[()]' names no type: list its values",
                                  form.span());
        return std::nullopt;
    }
    std::string type;
    bool nullable = false;
    for (const AstNode* value : values) {
        if (is_none_literal(*value)) {
            nullable = true;
            continue;
        }
        const std::string name = type_name_of(*value);
        if (name.empty() || (!type.empty() && name != type)) {
            diagnostics.emplace_back(Severity::Error, Stage::Outline,
                                      "unsupported Literal: its values must be int, bool, str, bytes or enum members, all "
                                      "of one type",
                                      value->span());
            return std::nullopt;
        }
        type = name;
    }
    if (!nullable) return name_node(type, form);
    AstNode none("Constant", form.span());
    none.set_field("value", AstValue());
    none.set_field("kind", AstValue());
    if (type.empty()) return none;  // `Literal[None]`
    AstNode either("BinOp", form.span());
    either.set_field("left", node_value(name_node(type, form)));
    either.set_field("op", node_value(AstNode("BitOr", form.span())));
    either.set_field("right", node_value(std::move(none)));
    return either;
}

void rewrite(AstNode& node, const LiteralNames& literal, DiagnosticSink& diagnostics) {
    for_each_child_value(node, [&](AstValue& value, const std::string&) {
        if (!is_literal_form(value.as_node(), literal)) {
            rewrite(value.as_node_mutable(), literal, diagnostics);
        } else if (std::optional<AstNode> type = type_of_literal(value.as_node(), diagnostics)) {
            value = node_value(std::move(*type));
        }
    });
}

}  // namespace

void desugar_literal_types(AstNode& module_ast, DiagnosticSink& diagnostics) {
    const LiteralNames literal = literal_names(module_ast);
    if (!literal.names.empty() || !literal.modules.empty()) rewrite(module_ast, literal, diagnostics);
}

}  // namespace natpy::frontend
