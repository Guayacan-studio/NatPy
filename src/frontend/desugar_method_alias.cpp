#include "desugar_method_alias.h"

#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace natpy::frontend {

namespace {

// `def name` renamed to `alias`, its `@name.setter`-like decorators included.
AstNode renamed_def(const AstNode& def, const std::string& name, const std::string& alias) {
    std::unique_ptr<AstNode> copy = clone_ast_node(def);
    *copy->get_mutable("name") = AstValue(alias);
    if (AstValue* decorators = copy->get_mutable("decorator_list"); decorators != nullptr && decorators->is_list()) {
        for (AstValue& d : decorators->as_list_mutable()) {
            if (!d.is_node() || d.as_node().kind() != "Attribute") continue;
            AstValue* base = d.as_node_mutable().get_mutable("value");
            if (base == nullptr || !base->is_node() || base->as_node().kind() != "Name") continue;
            if (base->as_node().string_field("id").value_or("") == name) {
                *base->as_node_mutable().get_mutable("id") = AstValue(alias);
            }
        }
    }
    return std::move(*copy);
}

void lower_class_body(std::vector<AstValue>& body) {
    std::vector<AstValue> out;
    for (AstValue& item : body) {
        const AstNode* stmt = item.is_node() ? &item.as_node() : nullptr;
        const AstNode* value = stmt != nullptr && stmt->kind() == "Assign" ? stmt->child("value") : nullptr;
        std::vector<AstValue> copies;
        if (value != nullptr && value->kind() == "Name") {
            const std::string name = value->string_field("id").value_or("");
            for (const AstValue& target : stmt->list("targets")) {
                if (!target.is_node() || target.as_node().kind() != "Name") continue;
                for (const AstValue& above : out) {
                    const AstNode* def = above.is_node() ? &above.as_node() : nullptr;
                    if (def == nullptr || (def->kind() != "FunctionDef" && def->kind() != "AsyncFunctionDef")) continue;
                    if (def->string_field("name").value_or("") != name) continue;
                    copies.push_back(AstValue(std::make_unique<AstNode>(
                        renamed_def(*def, name, target.as_node().string_field("id").value_or("")))));
                }
            }
        }
        if (copies.empty()) {
            out.push_back(std::move(item));
        } else {
            for (AstValue& copy : copies) out.push_back(std::move(copy));
        }
    }
    body = std::move(out);
}

void walk(AstNode& node) {
    for (auto& [name, value] : node.fields_mutable()) {
        if (value.is_node()) {
            walk(value.as_node_mutable());
        } else if (value.is_list()) {
            if (name == "body" && node.kind() == "ClassDef") lower_class_body(value.as_list_mutable());
            for (AstValue& item : value.as_list_mutable()) {
                if (item.is_node()) walk(item.as_node_mutable());
            }
        }
    }
}

}  // namespace

void desugar_method_aliases(AstNode& module_ast) { walk(module_ast); }

}  // namespace natpy::frontend
