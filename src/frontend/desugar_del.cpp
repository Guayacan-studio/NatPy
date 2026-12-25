#include "desugar_del.h"

#include <utility>
#include <vector>

namespace natpy::frontend {
namespace {

void flatten(std::vector<AstValue>& targets, std::vector<AstValue>& out) {
    for (AstValue& target : targets) {
        AstNode& node = target.as_node_mutable();
        if (node.kind() == "Tuple" || node.kind() == "List") {
            flatten(node.field("elts").as_list_mutable(), out);
        } else {
            out.push_back(std::move(target));
        }
    }
}

}  // namespace

void desugar_del_targets(AstNode& node) {
    for_each_child_value(node, [&](AstValue& child, const std::string&) {
        AstNode& stmt = child.as_node_mutable();
        if (stmt.kind() != "Delete") return desugar_del_targets(stmt);
        std::vector<AstValue> targets;
        flatten(stmt.field("targets").as_list_mutable(), targets);
        if (targets.empty()) {
            child = AstValue(std::make_unique<AstNode>("Pass", stmt.span()));
        } else {
            stmt.field("targets") = AstValue(std::move(targets));
        }
    });
}

}  // namespace natpy::frontend
