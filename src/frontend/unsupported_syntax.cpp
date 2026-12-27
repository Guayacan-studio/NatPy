#include "unsupported_syntax.h"

#include <string>

namespace natpy::frontend {

namespace {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;

// Where a node sits: imports are module-level only, a class cannot be declared inside a function, and only the body of a
// loop is left by `break` or repeated by `continue` (CPython says so after parsing, so no bridge does).
struct Scope {
    bool in_function = false;
    bool in_class_body = false;
    bool in_loop = false;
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
    if (k == "Break" && !scope.in_loop) return "'break' outside loop";
    if (k == "Continue" && !scope.in_loop) return "'continue' not properly in loop";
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
        inner = Scope{true, false, false};
    } else if (k == "ClassDef") {
        inner.in_class_body = true;
        inner.in_loop = false;
    }
    const bool loop = k == "For" || k == "While";
    for (const auto& [field, value] : node.fields()) {
        Scope at = inner;
        at.in_loop |= loop && field == "body";
        if (value.is_node()) walk(value.as_node(), at, here, diagnostics, found);
        if (!value.is_list()) continue;
        for (const AstNode& c : NodeRange(value.as_list())) walk(c, at, here, diagnostics, found);
    }
}

}  // namespace

bool reject_unsupported_syntax(const AstNode& module_ast, std::vector<Diagnostic>& diagnostics) {
    bool found = false;
    walk(module_ast, Scope{}, module_ast.span(), diagnostics, found);
    return found;
}

}  // namespace natpy::frontend
