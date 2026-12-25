#include "desugar_method_alias.h"

#include <memory>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace natpy::frontend {

namespace {

// `def name` renamed to `alias`, its `@name.setter`-like decorators included.
AstNode renamed_def(const AstNode& def, const std::string& name, const std::string& alias) {
    std::unique_ptr<AstNode> copy = clone_ast_node(def);
    copy->field("name") = AstValue(alias);
    for (AstValue& d : copy->field("decorator_list").as_list_mutable()) {
        if (d.as_node().kind() != "Attribute") continue;
        AstNode& base = d.as_node_mutable().field("value").as_node_mutable();
        if (base.string_field("id") == name) base.field("id") = AstValue(alias);
    }
    return std::move(*copy);
}

void lower_class_body(std::vector<AstValue>& body) {
    std::vector<AstValue> out;
    for (AstValue& item : body) {
        const AstNode& stmt = item.as_node();
        std::vector<AstValue> copies;
        if (stmt.kind() == "Assign" && stmt.node("value").kind() == "Name") {
            const std::string name = stmt.node("value").string_field("id").value_or("");
            for (const AstNode& target : stmt.nodes("targets")) {
                const std::optional<std::string> alias = target.string_field("id");
                if (!alias.has_value()) continue;
                for (const AstValue& above : out) {
                    const AstNode& def = above.as_node();
                    if (def.kind() != "FunctionDef" || def.string_field("name") != name) continue;
                    copies.push_back(AstValue(std::make_unique<AstNode>(renamed_def(def, name, *alias))));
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
    if (node.kind() == "ClassDef") lower_class_body(node.field("body").as_list_mutable());
    for_each_child_value(node, [](AstValue& child, const std::string&) { walk(child.as_node_mutable()); });
}

}  // namespace

void desugar_method_aliases(AstNode& module_ast) { walk(module_ast); }

}  // namespace natpy::frontend
