#include "unsupported_syntax.h"

#include <string>

namespace natpy::frontend {

namespace {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;

// Where a node sits: imports are module-level only, and a class cannot be declared inside a function.
struct Scope {
    bool in_function = false;
    bool in_class_body = false;
};

// The message for a node NatPy rejects, or nullptr for a supported one.
const char* unsupported_message(const AstNode& node, const Scope& scope) {
    const std::string& k = node.kind();
    if (k == "Match") return "'match' statements are not supported (pattern-matching.md is design-only)";
    if (k == "Await") return "'await' is not supported: NatPy has no async/await";
    if (k == "AsyncFunctionDef") return "'async def' is not supported: NatPy has no async/await";
    if (k == "AsyncFor") return "'async for' is not supported: NatPy has no async/await";
    if (k == "AsyncWith") return "'async with' is not supported: NatPy has no async/await";
    if (k == "comprehension" && node.int_field("is_async").value_or(0) != 0) {
        return "async comprehensions are not supported: NatPy has no async/await";
    }
    if ((k == "Import" || k == "ImportFrom") && (scope.in_function || scope.in_class_body)) {
        return "imports are only allowed at module level (modules.md §2)";
    }
    if (k == "ClassDef" && scope.in_function) {
        return "a class cannot be declared inside a function: declare it at module level";
    }
    return nullptr;
}

// `comprehension` clauses carry no span of their own, so they report at the enclosing expression.
void walk(const AstNode& node, const Scope& scope, const SourceSpan& enclosing, std::vector<Diagnostic>& diagnostics,
          bool& found) {
    const SourceSpan& here = node.kind() == "comprehension" ? enclosing : node.span();
    if (const char* message = unsupported_message(node, scope)) {
        diagnostics.emplace_back(Severity::Error, Stage::Parse, message, here);
        found = true;
    }
    Scope inner = scope;
    const std::string& k = node.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda") {
        inner = Scope{true, false};
    } else if (k == "ClassDef") {
        inner.in_class_body = true;
    }
    for (const auto& [name, value] : node.fields()) {
        (void)name;
        if (value.is_node()) {
            walk(value.as_node(), inner, here, diagnostics, found);
        } else if (value.is_list()) {
            for (const AstValue& item : value.as_list()) {
                if (item.is_node()) walk(item.as_node(), inner, here, diagnostics, found);
            }
        }
    }
}

}  // namespace

bool reject_unsupported_syntax(const AstNode& module_ast, std::vector<Diagnostic>& diagnostics) {
    bool found = false;
    walk(module_ast, Scope{}, module_ast.span(), diagnostics, found);
    return found;
}

}  // namespace natpy::frontend
