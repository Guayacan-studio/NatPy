#include "glue_call.h"

namespace natpy::frontend {

std::optional<GlueCall> glue_call(const AstNode& call) {
    if (call.kind() != "Call") return std::nullopt;
    if (callee_without_type_args(call).string_field("id") != "__emit_cpp__") return std::nullopt;
    GlueCall out;
    const std::vector<AstValue>& args = call.list("args");
    if (!args.empty() && args[0].is_node()) out.text = args[0].as_node().string_field("value").value_or("");
    for (const AstNode& keyword : call.nodes("keywords")) {
        const std::string name = keyword.string_field("arg").value_or("");
        const AstNode& value = keyword.node("value");
        if (name != "stores" && name != "nothrow") {
            out.args.push_back({name, &value});
            continue;
        }
        const AstValue* literal = value.kind() == "Constant" ? value.get("value") : nullptr;
        if (literal == nullptr || !literal->is_bool()) {
            out.bad_option = &value;
            continue;
        }
        (name == "stores" ? out.stores : out.nothrow) = literal->as_bool();
    }
    return out;
}

GlueCall glue_of(const AstNode* node) {
    if (node != nullptr && node->kind() == "Expr") node = &node->node("value");
    return node != nullptr ? glue_call(*node).value_or(GlueCall{}) : GlueCall{};
}

}  // namespace natpy::frontend
