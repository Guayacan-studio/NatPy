// decorators.h -- shared schema for user-defined function decorators
// (docs/03-semantics/function-decorators.md). One extractor, used by every
// stage that needs the shape of a decorator *definition*: S4 (interface.cpp
// synthesizes the wrapper template + impl functions), S5 (checker.cpp walks
// the wrapper body in its special scope and skips the template as an ordinary
// function), and S6 (emit_source.cpp emits the wrapper template and the
// per-application adapter/forwarding bodies).
#pragma once

#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/ast.h"
#include "../frontend/outline.h"

namespace natpy::sema {

// One custom argument of a decorator definition (shape B's keyword-only
// parameters), kept as syntax. `default_expr == nullptr` means the parameter
// is required at every application.
struct DecoratorCustomArg {
    std::string name;
    const natpy::frontend::AstNode* type_ann = nullptr;
    const natpy::frontend::AstNode* default_expr = nullptr;
};

// The validated contract of one decorator template definition, extracted
// from its AST. Every stage that lowers a decorator derives everything it
// needs from this structure + the owning ModuleOutline's AST.
struct DecoratorSchema {
    std::string name;          // the decorator's module-level name
    // For a local schema these are the owning module and `name`. For an
    // imported schema, `name` is the consumer's local binding while
    // `origin_name` names the template emitted by `defining_module`.
    std::string defining_module;
    std::string origin_name;
    const natpy::frontend::AstNode* def = nullptr;  // the template FunctionDef
    std::string func_param;    // the `Callable[P, R]` parameter name
    std::string wrapper_param; // the nested `wrapper`/`decorador` def name
    std::string args_param;    // the wrapper's `*args` parameter name
    std::string kwargs_param;  // the wrapper's `**kwargs` parameter name
    std::string return_var;    // the `TypeVar` name used as wrapper return (`R`)
    // The innermost `def wrapper(*args: P.args, **kwargs: P.kwargs) -> R`
    // node -- the one whose body becomes the wrapper template's body.
    const natpy::frontend::AstNode* innermost_wrapper = nullptr;
    std::vector<DecoratorCustomArg> custom_args;  // shape B only
    // `@wraps(<func_param>)` present on the innermost wrapper.
    bool has_wraps = false;
    // Shape A (false) vs shape B / decorator factory (true).
    bool is_factory = false;
    // The metadata attributes (`__name__`, `__qualname__`, `__module__`,
    // `__doc__`) read off the callable parameter inside the wrapper body.
    std::set<std::string> read_metadata;
    natpy::diagnostics::SourceSpan span;
};

// Validates one decorator template definition (function-decorators.md §3)
// and, on success, returns its schema. On any shape violation, emits an
// error diagnostic (substring-greppable by the negative fixtures) and returns
// nullopt. `wraps_imported` reports whether `from functools import wraps` is
// present.
std::optional<DecoratorSchema> validate_decorator_definition(
    const natpy::frontend::AstNode& template_def, bool wraps_imported,
    natpy::diagnostics::DiagnosticSink& diagnostics);

// The name the innermost wrapper body uses for its callable parameter
// (`func` in shape A, `actual_func` in shape B, function-decorators.md
// §3/§5). The wrapper declares only `(*args: P.args, **kwargs: P.kwargs)`,
// so its callable is a free variable bound by an enclosing def (the decorator
// itself in shape A, the nested `decorador` in shape B). Recovered from the
// mandatory `@wraps(<name>)` marker, which always names it.
std::string innermost_wrapper_callable_name(const DecoratorSchema& schema);

// True iff `decorator` (a decorator AST node) is the bare-name/call shape
// naming `name` -- same scope as outline.cpp's decorator_name_is.
bool decorator_is_bare_name(const natpy::frontend::AstNode& decorator, const std::string& name);

// True iff this module source contains `from <module> import <symbol>` (the
// mandatory `from functools import wraps` check, function-decorators.md §10).
bool module_imports_symbol(const natpy::frontend::ModuleOutline& outline, const std::string& module,
                           const std::string& symbol);

// True iff `value` is a compile-time constant (function-decorators.md §7):
// a bool/int/float/str literal, `None`, or a unary-`-` numeric constant.
bool decorator_arg_is_constant(const natpy::frontend::AstNode* value);

// The effective custom-argument constant for `name` in one application:
// the application's own argument value when supplied, else the template's
// default expression. Nullopt when neither exists (a required custom arg
// that the application omitted). Only called on already-validated shapes.
const natpy::frontend::AstNode* effective_custom_arg_value(
    const DecoratorSchema& schema, const std::string& name,
    const std::vector<natpy::frontend::DecoratorArg>& app_args);

}  // namespace natpy::sema
