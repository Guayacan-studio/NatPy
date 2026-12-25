#include "desugar_enum_cls.h"

#include <algorithm>
#include <string>

namespace natpy::frontend {

namespace {

bool names_enum_base(const AstNode& base) {
    const std::string name = base.string_field(base.kind() == "Attribute" ? "attr" : "id").value_or("");
    return name == "Enum" || name == "IntEnum" || name == "StrEnum";
}

bool is_enum(const AstNode& cls) {
    for (const AstNode& base : cls.nodes("bases")) {
        if (names_enum_base(base)) return true;
    }
    return false;
}

bool is_classmethod(const AstNode& def) {
    for (const AstNode& d : def.nodes("decorator_list")) {
        if (d.string_field("id") == "classmethod") return true;
    }
    return false;
}

// Whether anything in `n` binds `name` anew: an assignment, or the parameter of a nested function.
bool binds(const AstNode& n, const std::string& name) {
    if (n.string_field("arg") == name && n.kind() == "arg") return true;
    if (n.string_field("id") == name) return n.node("ctx").kind() != "Load";
    return any_child(n, [&](const AstNode& c) { return binds(c, name); });
}

void rename(AstNode& n, const std::string& from, const std::string& to) {
    if (n.string_field("id") == from) n.field("id") = AstValue(to);
    for_each_child_value(n, [&](AstValue& child, const std::string&) { rename(child.as_node_mutable(), from, to); });
}

}  // namespace

void desugar_enum_cls(AstNode& module_ast) {
    for (AstValue& stmt : module_ast.field("body").as_list_mutable()) {
        AstNode& cls = stmt.as_node_mutable();
        if (!is_enum(cls)) continue;
        const std::string name = cls.string_field("name").value_or("");
        for (AstValue& member : cls.field("body").as_list_mutable()) {
            AstNode& def = member.as_node_mutable();
            if (def.kind() != "FunctionDef" || !is_classmethod(def)) continue;
            const AstNode& args = def.node("args");
            const std::vector<AstValue>& first = args.list(args.list("posonlyargs").empty() ? "args" : "posonlyargs");
            if (first.empty()) continue;
            const std::string receiver = first[0].as_node().string_field("arg").value_or("");
            std::vector<AstValue>& body = def.field("body").as_list_mutable();
            if (std::any_of(body.begin(), body.end(), [&](const AstValue& s) { return binds(s.as_node(), receiver); })) {
                continue;
            }
            for (AstValue& s : body) rename(s.as_node_mutable(), receiver, name);
        }
    }
}

}  // namespace natpy::frontend
