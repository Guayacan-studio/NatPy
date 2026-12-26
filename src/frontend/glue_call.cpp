#include "glue_call.h"

namespace natpy::frontend {

std::optional<GlueCall> glue_call(const AstNode& call) {
    if (call.kind() != "Call" || callee_without_type_args(call).string_field("id") != "__emit_cpp__") return std::nullopt;
    GlueCall out;
    const std::vector<AstValue>& args = call.list("args");
    if (!args.empty()) out.text = args[0].as_node().string_field("value").value_or("");
    for (const AstNode& keyword : call.nodes("keywords")) {
        const std::string name = keyword.string_field("arg").value_or("");
        const AstNode& value = keyword.node("value");
        if (name != "stores" && name != "nothrow") {
            out.args.push_back({name, &value});
            continue;
        }
        const std::optional<bool> literal = value.kind() == "Constant" ? value.bool_field("value") : std::nullopt;
        if (literal.has_value()) {
            (name == "stores" ? out.stores : out.nothrow) = *literal;
        } else {
            out.bad_option = &value;
        }
    }
    return out;
}

GlueCall glue_of(const AstNode* node) {
    return glue_call(node->kind() == "Expr" ? node->node("value") : *node).value_or(GlueCall{});
}

}  // namespace natpy::frontend
