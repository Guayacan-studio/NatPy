#include "glue_call.h"

namespace natpy::frontend {

std::optional<GlueCall> glue_call(const AstNode& call) {
    if (call.kind() != "Call") return std::nullopt;
    const AstNode* func = call.child("func");
    if (func != nullptr && func->kind() == "Subscript") func = func->child("value");
    if (func == nullptr || func->kind() != "Name" || func->string_field("id").value_or("") != "__emit_cpp__") {
        return std::nullopt;
    }
    GlueCall out;
    const std::vector<AstValue>& args = call.list("args");
    if (!args.empty() && args[0].is_node()) out.text = args[0].as_node().string_field("value").value_or("");
    for (const AstValue& kv : call.list("keywords")) {
        if (!kv.is_node()) continue;
        const std::string name = kv.as_node().string_field("arg").value_or("");
        const AstNode* value = kv.as_node().child("value");
        if (name != "stores" && name != "nothrow") {
            out.args.push_back({name, value});
            continue;
        }
        const AstValue* literal = value != nullptr && value->kind() == "Constant" ? value->get("value") : nullptr;
        if (literal == nullptr || !literal->is_bool()) {
            out.bad_option = value;
            continue;
        }
        (name == "stores" ? out.stores : out.nothrow) = literal->as_bool();
    }
    return out;
}

GlueCall glue_of(const AstNode* node) {
    if (node != nullptr && node->kind() == "Expr") node = node->child("value");
    return node != nullptr ? glue_call(*node).value_or(GlueCall{}) : GlueCall{};
}

}  // namespace natpy::frontend
