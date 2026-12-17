#include "desugar_tstring.h"

#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace natpy::frontend {
namespace {

constexpr const char* kModuleAlias = "__natpy_templatelib";

using natpy::diagnostics::SourceSpan;

std::unique_ptr<AstNode> make_load_ctx(const SourceSpan& span) { return std::make_unique<AstNode>("Load", span); }

std::unique_ptr<AstNode> make_string_constant(const std::string& text, const SourceSpan& span) {
    auto c = std::make_unique<AstNode>("Constant", span);
    c->set_field("value", AstValue(text));
    c->set_field("kind", AstValue());
    return c;
}

std::unique_ptr<AstNode> make_none_constant(const SourceSpan& span) {
    auto c = std::make_unique<AstNode>("Constant", span);
    c->set_field("value", AstValue());
    c->set_field("kind", AstValue());
    return c;
}

// `__natpy_templatelib.<name>(args...)`
std::unique_ptr<AstNode> make_lib_call(const std::string& name, std::vector<AstValue> args, const SourceSpan& span) {
    auto module = std::make_unique<AstNode>("Name", span);
    module->set_field("id", AstValue(std::string(kModuleAlias)));
    module->set_field("ctx", AstValue(make_load_ctx(span)));
    auto func = std::make_unique<AstNode>("Attribute", span);
    func->set_field("value", AstValue(std::move(module)));
    func->set_field("attr", AstValue(name));
    func->set_field("ctx", AstValue(make_load_ctx(span)));
    auto call = std::make_unique<AstNode>("Call", span);
    call->set_field("func", AstValue(std::move(func)));
    call->set_field("args", AstValue(std::move(args)));
    call->set_field("keywords", AstValue(std::vector<AstValue>()));
    return call;
}

// CPython's Interpolation.conversion: the flag's character code, -1 for none.
std::unique_ptr<AstNode> conversion_constant(const AstValue* conv, const SourceSpan& span) {
    if (conv == nullptr || !conv->is_int() || conv->as_int() < 0) return make_none_constant(span);
    return make_string_constant(std::string(1, static_cast<char>(conv->as_int())), span);
}

std::unique_ptr<AstNode> lower_template(AstNode& tstr) {
    const SourceSpan span = tstr.span();
    std::vector<AstValue> args;
    AstValue* values = tstr.get_mutable("values");
    if (values != nullptr && values->is_list()) {
        for (AstValue& part_value : values->as_list_mutable()) {
            if (!part_value.is_node()) continue;
            AstNode& part = part_value.as_node_mutable();
            if (part.kind() != "Interpolation") {
                args.push_back(std::move(part_value));  // a literal text Constant
                continue;
            }
            std::vector<AstValue> interp_args;
            AstValue* value = part.get_mutable("value");
            interp_args.push_back(value != nullptr ? std::move(*value) : AstValue(make_none_constant(span)));
            const AstValue* text = part.get("str");
            interp_args.push_back(AstValue(make_string_constant(text != nullptr && text->is_string() ? text->as_string() : "",
                                                                part.span())));
            interp_args.push_back(AstValue(conversion_constant(part.get("conversion"), part.span())));
            AstValue* spec = part.get_mutable("format_spec");
            if (spec != nullptr && spec->is_node()) {
                interp_args.push_back(std::move(*spec));  // itself an f-string (JoinedStr)
            } else {
                interp_args.push_back(AstValue(make_string_constant("", part.span())));
            }
            args.push_back(AstValue(make_lib_call("Interpolation", std::move(interp_args), part.span())));
        }
    }
    return make_lib_call("Template", std::move(args), span);
}

// Rewrites every TemplateStr reachable from `node` (children first, so nested ones lower too).
bool rewrite(AstNode& node) {
    bool changed = false;
    for (auto& [name, value] : node.fields_mutable()) {
        (void)name;
        if (value.is_node()) {
            changed = rewrite(value.as_node_mutable()) || changed;
            if (value.as_node().kind() == "TemplateStr") {
                value = AstValue(lower_template(value.as_node_mutable()));
                changed = true;
            }
        } else if (value.is_list()) {
            for (AstValue& item : value.as_list_mutable()) {
                if (!item.is_node()) continue;
                changed = rewrite(item.as_node_mutable()) || changed;
                if (item.as_node().kind() == "TemplateStr") {
                    item = AstValue(lower_template(item.as_node_mutable()));
                    changed = true;
                }
            }
        }
    }
    return changed;
}

bool is_future_import_or_docstring(const AstNode& stmt, bool first) {
    if (stmt.kind() == "ImportFrom") return stmt.string_field("module").value_or("") == "__future__";
    if (first && stmt.kind() == "Expr") {
        const AstNode* v = stmt.child("value");
        const AstValue* c = v != nullptr && v->kind() == "Constant" ? v->get("value") : nullptr;
        return c != nullptr && c->is_string();
    }
    return false;
}

}  // namespace

bool desugar_template_strings(AstNode& module_ast) {
    if (!rewrite(module_ast)) return false;
    AstValue* body = module_ast.get_mutable("body");
    if (body == nullptr || !body->is_list()) return true;
    std::vector<AstValue>& stmts = body->as_list_mutable();
    size_t insert_at = 0;
    while (insert_at < stmts.size() && stmts[insert_at].is_node() &&
           is_future_import_or_docstring(stmts[insert_at].as_node(), insert_at == 0)) {
        ++insert_at;
    }
    const SourceSpan span = insert_at < stmts.size() && stmts[insert_at].is_node() ? stmts[insert_at].as_node().span()
                                                                                    : module_ast.span();
    auto alias = std::make_unique<AstNode>("alias", span);
    alias->set_field("name", AstValue(std::string("string.templatelib")));
    alias->set_field("asname", AstValue(std::string(kModuleAlias)));
    std::vector<AstValue> names;
    names.push_back(AstValue(std::move(alias)));
    auto import = std::make_unique<AstNode>("Import", span);
    import->set_field("names", AstValue(std::move(names)));
    stmts.insert(stmts.begin() + static_cast<std::ptrdiff_t>(insert_at), AstValue(std::move(import)));
    return true;
}

}  // namespace natpy::frontend
