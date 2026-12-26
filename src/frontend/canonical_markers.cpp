#include "canonical_markers.h"

#include <map>
#include <memory>
#include <optional>
#include <set>
#include <utility>
#include <vector>

namespace natpy::frontend {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;

namespace {

struct Marker {
    const char* name;    // the spelling later stages match
    const char* module;  // the module that exports it
    bool on_class;
    bool on_function;
};

constexpr Marker kMarkers[] = {
    {"dataclass", "dataclasses", true, false},
    {"value_type", "natpy", true, false},
    {"final", "typing", true, true},
    {"runtime_checkable", "typing", true, false},
    {"unique", "enum", true, false},
    {"__cpp_include__", "natpy", true, false},
    {"__instantiate__", "natpy", true, false},
    {"overload", "typing", false, true},
    {"abstractmethod", "abc", false, true},
    {"abstractmethod", "typing", false, true},
    {"property", "builtins", false, true},
    {"staticmethod", "builtins", false, true},
    {"classmethod", "builtins", false, true},
    {"lru_cache", "functools", false, true},
    {"cache", "functools", false, true},
    {"__inline__", "natpy", false, true},
    {"__noexcept__", "natpy", false, true},
    {"__opaque_body__", "natpy", false, true},
};

std::string id_of(const AstNode& name) { return name.string_field("id").value_or(""); }

// `a.b.c` as written, or nullopt for any other expression.
std::optional<std::string> dotted_text(const AstNode& node) {
    if (node.kind() == "Name") return id_of(node);
    if (node.kind() != "Attribute") return std::nullopt;
    std::optional<std::string> base = dotted_text(node.node("value"));
    if (!base.has_value()) return std::nullopt;
    return *base + "." + node.string_field("attr").value_or("");
}

class Canonicalizer {
public:
    Canonicalizer(const std::string& dotted_name, DiagnosticSink& diagnostics)
        : dotted_name_(dotted_name), diagnostics_(diagnostics) {}

    void run(AstNode& module_ast) {
        std::vector<AstValue>& body = module_ast.field("body").as_list_mutable();
        collect_bindings(module_ast.nodes("body"));
        name_special_forms(module_ast);
        for (AstValue& v : body) {
            AstNode& stmt = v.as_node_mutable();
            if (stmt.kind() == "ClassDef") {
                visit_class(stmt);
            } else if (is_def(stmt)) {
                visit_def(stmt);
            }
        }
    }

private:
    // The names later stages recognize by spelling, in whatever way the module spells them (`Cb` after `from typing import
    // Callable as Cb`, `typing.ClassVar`, `enum.Enum`), are spelled by their own name from here on.
    void name_special_forms(AstNode& node) {
        for_each_child_value(node, [&](AstValue& child, const std::string&) { name_special_form(child); });
    }

    void name_special_form(AstValue& value) {
        static const std::set<std::string> kForms = {
            "typing.Callable", "collections.abc.Callable", "typing.Optional", "typing.Union", "typing.Final",
            "typing.ClassVar", "typing.Protocol", "typing.NoReturn", "typing.Never", "enum.Enum", "enum.IntEnum",
            "enum.StrEnum", "enum.auto",
        };
        AstNode& node = value.as_node_mutable();
        const std::optional<std::string> qualified = qualified_name(node);
        if (!qualified.has_value() || kForms.count(*qualified) == 0) return name_special_forms(node);
        const std::string name = qualified->substr(qualified->rfind('.') + 1);
        const auto other = symbols_.find(name);  // the module's own `Final` keeps the name
        if (other == symbols_.end() || other->second == *qualified) value = name_node(name, node.span());
    }

    static bool is_def(const AstNode& n) { return n.kind() == "FunctionDef"; }

    void error(const SourceSpan& span, std::string message) {
        diagnostics_.emplace_back(Severity::Error, Stage::Outline, std::move(message), span);
    }

    // `typing_extensions` re-exports `typing`'s markers.
    static std::string home_name(const std::string& qualified) {
        static const std::string kExtensions = "typing_extensions.";
        return qualified.rfind(kExtensions, 0) == 0 ? "typing." + qualified.substr(kExtensions.size()) : qualified;
    }

    // The arms of a conditional import (modules.md §9) are all collected, since S2.6 selects one only later. A name
    // they bind to different things has no single meaning here (`ambiguous_`).
    void collect_bindings(const NodeRange& stmts) {
        for (const AstNode& stmt : stmts) {
            const std::string& kind = stmt.kind();
            if (kind == "If") {
                const std::map<std::string, std::string> before = symbols_;
                collect_bindings(stmt.nodes("body"));
                const std::map<std::string, std::string> then = std::exchange(symbols_, before);
                collect_bindings(stmt.nodes("orelse"));
                for (const auto& [name, qualified] : then) {
                    const auto [it, added] = symbols_.emplace(name, qualified);
                    if (!added && it->second != qualified) ambiguous_.emplace(name, qualified);
                }
            } else if (is_def(stmt) || kind == "ClassDef") {
                symbols_[stmt.string_field("name").value_or("")] = dotted_name_ + "." + stmt.string_field("name").value_or("");
            } else if (kind == "AnnAssign") {
                const std::string name = id_of(stmt.node("target"));
                if (!name.empty()) symbols_[name] = dotted_name_ + "." + name;
            } else if (kind == "Import" || kind == "ImportFrom") {
                collect_import(stmt);
            }
        }
    }

    void collect_import(const AstNode& stmt) {
        const std::string from = stmt.string_field("module").value_or("");  // absolute by now (resolve_relative_import)
        for (const AstNode& v : stmt.nodes("names")) {
            const std::string name = v.string_field("name").value_or("");
            const std::optional<std::string> alias = v.string_field("asname");
            if (stmt.kind() == "ImportFrom") {
                symbols_[alias.value_or(name)] = home_name(from + "." + name);
            } else {
                // `import a.b` binds `a`; `import a.b as c` binds the submodule itself.
                const std::string top = name.substr(0, name.find('.'));
                modules_[alias.value_or(top)] = alias.has_value() ? name : top;
            }
        }
    }

    // The `module.name` a decorator callee or `field` refers to: nullopt when it is not a dotted name or when nothing
    // in the module binds its first component.
    std::optional<std::string> qualified_name(const AstNode& callee) const {
        std::optional<std::string> text = dotted_text(callee);
        if (!text.has_value()) return std::nullopt;
        const size_t dot = text->find('.');
        const std::string head = text->substr(0, dot);
        const std::string rest = dot == std::string::npos ? "" : text->substr(dot);
        if (auto it = symbols_.find(head); it != symbols_.end()) return it->second + rest;
        if (auto it = modules_.find(head); it != modules_.end()) return home_name(it->second + rest);
        return std::nullopt;
    }

    static const Marker* find_marker(const std::string& qualified) {
        for (const Marker& m : kMarkers) {
            if (qualified == std::string(m.module) + "." + m.name) return &m;
        }
        return nullptr;
    }

    // An unbound bare name is taken for the marker it spells: a builtin (`property`), or one whose import is missing.
    static const Marker* find_unbound_marker(const std::string& name) {
        for (const Marker& m : kMarkers) {
            if (name == m.name && std::string(m.module) != "functools" && std::string(m.module) != "enum") return &m;
        }
        return nullptr;
    }

    static const Marker* find_marker_spelled(const std::string& name) {
        for (const Marker& m : kMarkers) {
            if (name == m.name) return &m;
        }
        return nullptr;
    }

    static AstValue name_node(const std::string& id, const SourceSpan& span) {
        auto node = std::make_unique<AstNode>("Name", span);
        node->set_field("id", AstValue(id));
        node->set_field("ctx", AstValue(std::make_unique<AstNode>("Load", span)));
        return AstValue(std::move(node));
    }

    static void set_callee(AstValue& expr, const std::string& id) {
        AstNode& node = expr.as_node_mutable();
        const SourceSpan span = decorator_callee(node).span();
        if (node.kind() == "Call") {
            node.field("func") = name_node(id, span);
        } else {
            expr = name_node(id, span);
        }
    }

    // `default_factory=list` written as `lambda: list()`: a default is an expression of its own module.
    static void call_named_factory(AstNode& field_call) {
        for (AstValue& kw : field_call.field("keywords").as_list_mutable()) {
            if (kw.as_node().string_field("arg") != "default_factory") continue;
            AstValue& factory = kw.as_node_mutable().field("value");
            if (factory.as_node().kind() != "Name" && factory.as_node().kind() != "Attribute") continue;
            const SourceSpan span = factory.as_node().span();
            AstNode call("Call", span);
            call.set_field("func", std::move(factory));
            call.set_field("args", AstValue(std::vector<AstValue>{}));
            call.set_field("keywords", AstValue(std::vector<AstValue>{}));
            AstNode args("arguments", span);
            for (const char* list : {"posonlyargs", "args", "kwonlyargs", "kw_defaults", "defaults"}) {
                args.set_field(list, AstValue(std::vector<AstValue>{}));
            }
            AstNode lambda("Lambda", span);
            lambda.set_field("args", AstValue(std::make_unique<AstNode>(std::move(args))));
            lambda.set_field("body", AstValue(std::make_unique<AstNode>(std::move(call))));
            factory = AstValue(std::make_unique<AstNode>(std::move(lambda)));
        }
    }

    // The marker `deco` means, its callee rewritten to the canonical spelling; nullptr when it is none.
    const Marker* canonicalize(AstValue& deco) {
        const AstNode& callee = decorator_callee(deco.as_node());
        const std::optional<std::string> qualified = qualified_name(callee);
        const Marker* marker = qualified.has_value()        ? find_marker(*qualified)
                               : callee.kind() == "Name" ? find_unbound_marker(id_of(callee))
                                                          : nullptr;
        if (marker != nullptr && !qualified.has_value() && std::string(marker->name).rfind("__", 0) == 0) {
            error(deco.as_node().span(), missing_natpy_import_message(marker->name));
        }
        if (marker != nullptr && !(callee.kind() == "Name" && id_of(callee) == marker->name)) {
            set_callee(deco, marker->name);
        }
        return marker;
    }

    // A decorator whose name one arm of a conditional import binds to a marker and the other to something else.
    bool reject_ambiguous(const AstNode& deco) {
        const std::optional<std::string> text = dotted_text(decorator_callee(deco));
        if (!text.has_value()) return false;
        auto other = ambiguous_.find(*text);
        if (other == ambiguous_.end()) return false;
        const std::string& bound = symbols_.at(*text);
        if (find_marker(other->second) == nullptr && find_marker(bound) == nullptr) return false;
        error(deco.span(), "decorator '@" + *text + "' is '" + other->second + "' in one arm of a conditional import and '" +
                               bound + "' in the other: give them different names (function-decorators.md §2)");
        return true;
    }

    // A bare name that spells a marker but is bound to something else, or to nothing: later stages match the spelling, so
    // it cannot be left in place.
    bool reject_impostor(const AstNode& deco) {
        const AstNode& callee = decorator_callee(deco);
        if (callee.kind() != "Name") return false;
        const Marker* spelled = find_marker_spelled(id_of(callee));
        if (spelled == nullptr) return false;
        const std::string name = spelled->name;
        const std::string import = "import '" + name + "' from '" + spelled->module + "'";
        const std::optional<std::string> qualified = qualified_name(callee);
        error(deco.span(), qualified.has_value()
                               ? "decorator '@" + name + "' refers to '" + *qualified + "' here, not to '" + spelled->module +
                                     "." + name + "', whose name NatPy reserves for decorators -- " + import +
                                     ", or give your own decorator another name"
                               : "decorator '@" + name + "' is not imported: " + import +
                                     " to use it (function-decorators.md §2)");
        return true;
    }

    void visit_class(AstNode& cls) {
        const std::string cls_name = cls.string_field("name").value_or("");
        for (AstValue& deco : cls.field("decorator_list").as_list_mutable()) visit_class_decorator(deco, cls_name);
        for (AstValue& v : cls.field("body").as_list_mutable()) {
            AstNode& item = v.as_node_mutable();
            if (is_def(item)) {
                visit_def(item);
            } else if (item.kind() == "AnnAssign") {
                AstValue& value = item.field("value");
                if (!value.is_node() || value.as_node().kind() != "Call") continue;
                if (qualified_name(decorator_callee(value.as_node())) == kDataclassFieldMarker) {
                    set_callee(value, kDataclassFieldMarker);
                    call_named_factory(value.as_node_mutable());
                }
            }
        }
    }

    void visit_class_decorator(AstValue& deco, const std::string& cls_name) {
        if (reject_ambiguous(deco.as_node())) return;
        const Marker* marker = canonicalize(deco);
        const AstNode& node = deco.as_node();
        if (marker != nullptr ? marker->on_class : reject_impostor(node)) return;
        const std::optional<std::string> text = dotted_text(decorator_callee(node));
        const std::optional<std::string> qualified = qualified_name(decorator_callee(node));
        if (qualified.has_value() && qualified->rfind("enum.", 0) == 0) {
            error(node.span(), "class '" + cls_name + "' uses unsupported enum decorator '@" + *text +
                                   "' (value-vs-reference.md §7 -- not implemented)");
            return;
        }
        error(node.span(), "class decorator " + (text.has_value() ? "'@" + *text + "' " : std::string()) + "on '" + cls_name +
                               "' is not supported: NatPy resolves class decorators at compile time and knows only "
                               "'dataclass', 'value_type', 'final', 'runtime_checkable', 'enum.unique', "
                               "'__cpp_include__' and '__instantiate__' (classes-inheritance.md §5)");
    }

    void visit_def(AstNode& def) {
        const std::string name = def.string_field("name").value_or("");
        for (AstValue& deco : def.field("decorator_list").as_list_mutable()) visit_def_decorator(deco, name);
        visit_nested(def);
    }

    void visit_def_decorator(AstValue& deco, const std::string& def_name) {
        // `@x.setter` / `@x.deleter`: `x` is the property of that name, which wins over a module called like it.
        if (deco.as_node().kind() == "Attribute") {
            const std::string property = id_of(deco.as_node().node("value"));
            const std::string attr = deco.as_node().string_field("attr").value_or("");
            if ((attr == "setter" || attr == "deleter") && !property.empty() &&
                (property == def_name || modules_.count(property) == 0)) {
                if (property == def_name) return;
                error(deco.as_node().span(), "'@" + property + "." + attr + "' decorates '" + def_name + "': the " + attr +
                                                 " of property '" + property + "' must be named '" + property +
                                                 "' too (classes-inheritance.md §7)");
                return;
            }
        }
        if (reject_ambiguous(deco.as_node())) return;
        const Marker* marker = canonicalize(deco);
        const AstNode& node = deco.as_node();
        static const std::set<std::string> takes_the_function = {"property", "staticmethod",   "classmethod",
                                                                 "overload", "abstractmethod", "final"};
        const std::string known = node.kind() == "Call" ? id_of(node.node("func")) : "";
        if (takes_the_function.count(known) != 0) {
            error(node.span(), "'@" + known + "' takes no parentheses: it is given the function itself");
            return;
        }
        if (marker != nullptr ? marker->on_function : reject_impostor(node)) return;
        const AstNode& callee = decorator_callee(node);
        // S4 validates these as user-defined decorators and reports the ones that are not.
        if (marker == nullptr &&
            (callee.kind() == "Name" || (callee.kind() == "Attribute" && modules_.count(id_of(callee.node("value"))) != 0))) {
            return;
        }
        const std::optional<std::string> text = dotted_text(callee);
        error(node.span(), "decorator " + (text.has_value() ? "'@" + *text + "' " : std::string()) + "on '" + def_name +
                               "' is not supported: a function decorator is one NatPy knows, a module-level decorator "
                               "function by name, or one of an imported module as '@module.name' "
                               "(function-decorators.md §2)");
    }

    // A nested `def` lowers to a C++ lambda, which no decorator is applied to: only `functools.wraps`, whose metadata
    // a local function does not expose, may stand on one.
    void visit_nested(AstNode& node) {
        for_each_child_value(node, [&](AstValue& value, const std::string& field) {
            if (field == "decorator_list") return;
            AstNode& child = value.as_node_mutable();
            if (is_def(child)) {
                const std::string name = child.string_field("name").value_or("");
                for (AstValue& deco : child.field("decorator_list").as_list_mutable()) visit_nested_decorator(deco, name);
            }
            visit_nested(child);
        });
    }

    void visit_nested_decorator(AstValue& deco, const std::string& def_name) {
        const AstNode& callee = decorator_callee(deco.as_node());
        const std::optional<std::string> qualified = qualified_name(callee);
        if (qualified == std::optional<std::string>("functools.wraps")) {
            set_callee(deco, "wraps");
            return;
        }
        const std::optional<std::string> text = dotted_text(callee);
        if (!qualified.has_value() && text == std::optional<std::string>("wraps")) {
            error(deco.as_node().span(), "'" + def_name + "' uses '@wraps(...)' but 'from functools import wraps' is missing "
                                         "(function-decorators.md §10)");
            return;
        }
        error(deco.as_node().span(), "decorator " + (text.has_value() ? "'@" + *text + "' " : std::string()) +
                                         "on the nested function '" + def_name +
                                         "' is not supported: decorate a module-level function instead "
                                         "(function-decorators.md §2)");
    }

    const std::string& dotted_name_;
    DiagnosticSink& diagnostics_;
    std::map<std::string, std::string> symbols_;  // local name -> `module.name`
    std::map<std::string, std::string> modules_;  // local name -> module
    std::map<std::string, std::string> ambiguous_;  // what another conditional arm binds a name of `symbols_` to
};

}  // namespace

std::string missing_natpy_import_message(const std::string& name) {
    return "'" + name + "' is used without 'from natpy import " + name +
           "' -- the cpp-glue primitives (__cpp_include__, __emit_cpp__, __inline__, __noexcept__, __opaque_body__, "
           "__instantiate__) must be imported like any other non-builtin symbol before use "
           "(docs/04-compiler-internals/cpp-glue.md)";
}

void canonicalize_compiler_markers(AstNode& module_ast, const std::string& dotted_name, DiagnosticSink& diagnostics) {
    Canonicalizer(dotted_name, diagnostics).run(module_ast);
}

}  // namespace natpy::frontend
