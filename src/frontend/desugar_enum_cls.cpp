#include "desugar_enum_cls.h"

#include <algorithm>
#include <string>

namespace natpy::frontend {

namespace {

bool names_enum_base(const AstNode& base) {
    const std::string name = base.kind() == "Name"        ? base.string_field("id").value_or("")
                             : base.kind() == "Attribute" ? base.string_field("attr").value_or("")
                                                          : "";
    return name == "Enum" || name == "IntEnum" || name == "StrEnum";
}

bool is_classmethod(const AstNode& def) {
    const std::vector<AstValue>& decorators = def.list("decorator_list");
    return std::any_of(decorators.begin(), decorators.end(), [](const AstValue& d) {
        return d.is_node() && d.as_node().kind() == "Name" && d.as_node().string_field("id") == "classmethod";
    });
}

// Whether anything in `n` binds `name` anew: an assignment, or the parameter of a nested function.
bool binds(const AstNode& n, const std::string& name) {
    if (n.kind() == "arg" && n.string_field("arg") == name) return true;
    if (n.kind() == "Name" && n.string_field("id") == name) {
        const AstNode* ctx = n.child("ctx");
        return ctx != nullptr && ctx->kind() != "Load";
    }
    for (const auto& [_, value] : n.fields()) {
        if (value.is_node() && binds(value.as_node(), name)) return true;
        if (!value.is_list()) continue;
        for (const AstValue& v : value.as_list()) {
            if (v.is_node() && binds(v.as_node(), name)) return true;
        }
    }
    return false;
}

void rename(AstNode& n, const std::string& from, const std::string& to) {
    for (auto& [field, value] : n.fields_mutable()) {
        if (n.kind() == "Name" && field == "id" && value.is_string() && value.as_string() == from) value = AstValue(to);
        if (value.is_node()) rename(value.as_node_mutable(), from, to);
        if (!value.is_list()) continue;
        for (AstValue& v : value.as_list_mutable()) {
            if (v.is_node()) rename(v.as_node_mutable(), from, to);
        }
    }
}

}  // namespace

void desugar_enum_cls(AstNode& module_ast) {
    AstValue* module_body = module_ast.get_mutable("body");
    if (module_body == nullptr || !module_body->is_list()) return;
    for (AstValue& stmt : module_body->as_list_mutable()) {
        if (!stmt.is_node() || stmt.as_node().kind() != "ClassDef") continue;
        AstNode& cls = stmt.as_node_mutable();
        const std::vector<AstValue>& bases = cls.list("bases");
        if (std::none_of(bases.begin(), bases.end(),
                         [](const AstValue& b) { return b.is_node() && names_enum_base(b.as_node()); })) {
            continue;
        }
        const std::string name = cls.string_field("name").value_or("");
        for (AstValue& member : cls.get_mutable("body")->as_list_mutable()) {
            if (!member.is_node() || member.as_node().kind() != "FunctionDef" || !is_classmethod(member.as_node())) continue;
            AstNode& def = member.as_node_mutable();
            const AstNode* args = def.child("args");
            if (args == nullptr) continue;
            const std::vector<AstValue>& first = args->list(args->list("posonlyargs").empty() ? "args" : "posonlyargs");
            if (first.empty() || !first[0].is_node()) continue;
            const std::string receiver = first[0].as_node().string_field("arg").value_or("");
            std::vector<AstValue>& body = def.get_mutable("body")->as_list_mutable();
            if (receiver.empty() || std::any_of(body.begin(), body.end(), [&](const AstValue& s) {
                    return s.is_node() && binds(s.as_node(), receiver);
                })) {
                continue;
            }
            for (AstValue& s : body) {
                if (s.is_node()) rename(s.as_node_mutable(), receiver, name);
            }
        }
    }
}

}  // namespace natpy::frontend
