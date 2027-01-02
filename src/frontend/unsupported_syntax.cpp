#include "unsupported_syntax.h"

#include <algorithm>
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
    bool in_async = false;            // the body of an `async def`
    bool in_async_generator = false;  // of one that yields
};

bool yields(const AstNode& n) {
    if (n.kind() == "Yield") return true;
    if (n.kind() == "FunctionDef" || n.kind() == "AsyncFunctionDef" || n.kind() == "Lambda") return false;
    return any_child(n, yields);
}

bool awaits(const AstNode& n) {
    if (n.kind() == "Await" || (n.kind() == "comprehension" && n.int_field("is_async").value_or(0) != 0)) return true;
    return n.kind() != "Lambda" && any_child(n, awaits);
}

// A generator expression that awaits anything but in its first iterable, which is evaluated where it is written.
bool is_async_generator_expression(const AstNode& n) {
    if (n.kind() != "GeneratorExp") return false;
    if (awaits(n.node("elt"))) return true;
    bool first = true;
    for (const AstNode& clause : n.nodes("generators")) {
        if (!first && awaits(clause)) return true;
        if (first) {
            if (clause.int_field("is_async").value_or(0) != 0) return true;
            for (const AstNode& test : clause.nodes("ifs")) {
                if (awaits(test)) return true;
            }
        }
        first = false;
    }
    return false;
}

// The message for a node NatPy rejects, or nullptr for a supported one.
const char* unsupported_message(const AstNode& node, const Scope& scope) {
    const std::string& k = node.kind();
    if (!scope.in_async) {
        const bool async_clause = k == "comprehension" && node.int_field("is_async").value_or(0) != 0;
        if (k == "Await") return scope.in_function ? "'await' outside async function" : "'await' outside function";
        if (k == "AsyncFor") return "'async for' outside async function";
        if (k == "AsyncWith") return "'async with' outside async function";
        if (async_clause) return "asynchronous comprehension outside of an asynchronous function";
    }
    if (is_async_generator_expression(node)) {
        return "an asynchronous generator expression is not supported: write an 'async def' that yields, or a list "
               "comprehension (async.md §8)";
    }
    if (k == "YieldFrom" && scope.in_async) return "'yield from' inside async function";
    if (k == "Return" && scope.in_async_generator && node.child("value") != nullptr) {
        return "'return' with value in async generator";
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
        inner.in_async = k == "AsyncFunctionDef";
        if (inner.in_async) {
            const NodeRange body = node.nodes("body");
            inner.in_async_generator = std::any_of(body.begin(), body.end(), yields);
        }
    } else if (k == "ClassDef") {
        inner.in_class_body = true;
        inner.in_loop = false;
    }
    const bool loop = k == "For" || k == "AsyncFor" || k == "While";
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
