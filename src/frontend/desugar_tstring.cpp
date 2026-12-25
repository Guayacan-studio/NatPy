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
std::unique_ptr<AstNode> conversion_constant(int64_t conversion, const SourceSpan& span) {
    if (conversion < 0) return make_none_constant(span);
    return make_string_constant(std::string(1, static_cast<char>(conversion)), span);
}

std::unique_ptr<AstNode> lower_template(AstNode& tstr) {
    std::vector<AstValue> args;
    for (AstValue& part_value : tstr.field("values").as_list_mutable()) {
        AstNode& part = part_value.as_node_mutable();
        if (part.kind() != "Interpolation") {
            args.push_back(std::move(part_value));  // a literal text Constant
            continue;
        }
        const SourceSpan& span = part.span();
        std::vector<AstValue> interp_args;
        interp_args.push_back(std::move(part.field("value")));
        interp_args.push_back(AstValue(make_string_constant(part.field("str").as_string(), span)));
        interp_args.push_back(AstValue(conversion_constant(part.field("conversion").as_int(), span)));
        AstValue& spec = part.field("format_spec");  // itself an f-string (JoinedStr)
        interp_args.push_back(spec.is_node() ? std::move(spec) : AstValue(make_string_constant("", span)));
        args.push_back(AstValue(make_lib_call("Interpolation", std::move(interp_args), span)));
    }
    return make_lib_call("Template", std::move(args), tstr.span());
}

// Rewrites every TemplateStr reachable from `node` (children first, so nested ones lower too).
bool rewrite(AstNode& node) {
    bool changed = false;
    for_each_child_value(node, [&](AstValue& value, const std::string&) {
        if (rewrite(value.as_node_mutable())) changed = true;
        if (value.as_node().kind() != "TemplateStr") return;
        value = AstValue(lower_template(value.as_node_mutable()));
        changed = true;
    });
    return changed;
}

}  // namespace

bool desugar_template_strings(AstNode& module_ast) {
    if (!rewrite(module_ast)) return false;
    // The module's docstring stays its first statement; there is one, since it holds a template string.
    std::vector<AstValue>& stmts = module_ast.field("body").as_list_mutable();
    const SourceSpan span = stmts.front().as_node().span();
    auto alias = std::make_unique<AstNode>("alias", span);
    alias->set_field("name", AstValue(std::string("string.templatelib")));
    alias->set_field("asname", AstValue(std::string(kModuleAlias)));
    std::vector<AstValue> names;
    names.push_back(AstValue(std::move(alias)));
    auto import = std::make_unique<AstNode>("Import", span);
    import->set_field("names", AstValue(std::move(names)));
    const bool has_docstring = stmts.front().as_node().kind() == "Expr";
    stmts.insert(stmts.begin() + (has_docstring ? 1 : 0), AstValue(std::move(import)));
    return true;
}

}  // namespace natpy::frontend
