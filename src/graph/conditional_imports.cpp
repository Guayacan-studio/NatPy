#include "conditional_imports.h"

#include <cstddef>
#include <optional>
#include <utility>
#include <vector>

namespace natpy::graph {

namespace {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::ImportKind;
using natpy::frontend::LiteralConst;
using natpy::frontend::ModuleOutline;

// Names a module has bound so far in its import prologue, in source order.
struct Bindings {
    std::map<std::string, std::pair<std::string, std::string>> symbols;  // local -> (module, name)
    std::map<std::string, std::string> modules;                          // `a.b` / alias -> module
};

void record_bindings(const AstNode& stmt, Bindings& b) {
    if (stmt.kind() == "ImportFrom") {
        std::string module = stmt.string_field("module").value_or("");
        for (const AstNode& a : stmt.nodes("names")) {
            std::string name = a.string_field("name").value_or("");
            b.symbols[a.string_field("asname").value_or(name)] = {module, name};
        }
    } else {
        for (const AstNode& a : stmt.nodes("names")) {
            std::string module = a.string_field("name").value_or("");
            b.modules[a.string_field("asname").value_or(module)] = module;
        }
    }
}

bool truthy(const LiteralConst& v) { return v.value != 0; }

LiteralConst make_bool(bool v) { return LiteralConst{v ? 1 : 0, true}; }

class Selector {
public:
    Selector(std::map<std::string, ModuleOutline>& outlines,
             const std::map<std::string, ExternalConstants>& external, DiagnosticSink& diagnostics)
        : outlines_(outlines), external_(external), diagnostics_(diagnostics) {}

    void select_module(const std::string& module) {
        int& state = state_[module];
        if (state != 0) return;
        state = 1;
        ModuleOutline& outline = outlines_.at(module);
        std::vector<AstValue>& body = outline.ast.field("body").as_list_mutable();
        Bindings bindings;
        std::vector<AstValue> spliced;
        for (AstValue& v : body) {
            const std::string& kind = v.as_node().kind();
            if (kind == "If") {
                const size_t first = spliced.size();
                take_arm(v.as_node_mutable(), bindings, spliced);
                for (size_t i = first; i < spliced.size(); ++i) {
                    natpy::frontend::extract_import_statement(spliced[i].as_node(), outline, diagnostics_);
                }
                continue;
            }
            if (kind == "Import" || kind == "ImportFrom") record_bindings(v.as_node(), bindings);
            spliced.push_back(std::move(v));
        }
        body = std::move(spliced);
        state_[module] = 2;
    }

private:
    // Evaluates `if_node`'s condition and moves the selected arm's statements
    // (nested blocks flattened the same way) into `out`.
    void take_arm(AstNode& if_node, Bindings& bindings, std::vector<AstValue>& out) {
        const AstNode& test = if_node.node("test");
        std::optional<LiteralConst> cond = eval(test, bindings);
        if (!cond.has_value()) return;
        for (AstValue& v : if_node.field(truthy(*cond) ? "body" : "orelse").as_list_mutable()) {
            if (v.as_node().kind() == "If") {
                take_arm(v.as_node_mutable(), bindings, out);
                continue;
            }
            record_bindings(v.as_node(), bindings);
            out.push_back(std::move(v));
        }
    }

    // Python semantics over int/bool (S2 already rejected every other shape).
    std::optional<LiteralConst> eval(const AstNode& node, const Bindings& bindings) {
        const std::string& kind = node.kind();
        if (kind == "Constant") {
            if (std::optional<bool> b = node.bool_field("value")) return make_bool(*b);
            return LiteralConst{node.get("value")->as_int(), false};
        }
        if (kind == "UnaryOp") {
            std::optional<LiteralConst> v = eval(node.node("operand"), bindings);
            if (!v.has_value()) return std::nullopt;
            return node.node("op").kind() == "Not" ? make_bool(!truthy(*v)) : LiteralConst{-v->value, false};
        }
        if (kind == "BoolOp") {
            bool is_and = node.node("op").kind() == "And";
            std::optional<LiteralConst> last;
            for (const AstNode& v : node.nodes("values")) {
                last = eval(v, bindings);
                if (!last.has_value()) return std::nullopt;
                if (truthy(*last) != is_and) return last;
            }
            return last;
        }
        if (kind == "Compare") {
            const AstNode& left_node = node.node("left");
            std::optional<LiteralConst> left = eval(left_node, bindings);
            if (!left.has_value()) return std::nullopt;
            const std::vector<AstValue>& ops = node.list("ops");
            const std::vector<AstValue>& rhs = node.list("comparators");
            for (std::size_t i = 0; i < ops.size(); ++i) {
                std::optional<LiteralConst> right = eval(rhs[i].as_node(), bindings);
                if (!right.has_value()) return std::nullopt;
                const std::string& op = ops[i].as_node().kind();
                int64_t a = left->value;
                int64_t b = right->value;
                bool holds = op == "Eq" ? a == b : op == "NotEq" ? a != b : op == "Lt" ? a < b
                           : op == "LtE" ? a <= b : op == "Gt" ? a > b : a >= b;
                if (!holds) return make_bool(false);
                left = right;
            }
            return make_bool(true);
        }
        if (kind == "Name") {
            std::string id = node.string_field("id").value_or("");
            auto it = bindings.symbols.find(id);
            if (it == bindings.symbols.end()) {
                error("'" + id + "' in a conditional import condition must be a constant imported earlier with "
                      "'from <module> import " + id + "'",
                      node.span());
                return std::nullopt;
            }
            return constant(it->second.first, it->second.second, node.span(), 0);
        }
        // `module.name`: a dotted name, as S2 checked.
        std::string dotted;
        const AstNode* base = &node.node("value");
        for (; base->kind() == "Attribute"; base = &base->node("value")) {
            dotted = "." + base->string_field("attr").value_or("") + dotted;
        }
        dotted = base->string_field("id").value_or("") + dotted;
        auto it = bindings.modules.find(dotted);
        if (it == bindings.modules.end()) {
            error("'" + dotted + "' in a conditional import condition must be a module imported earlier with "
                  "'import'",
                  node.span());
            return std::nullopt;
        }
        return constant(it->second, node.string_field("attr").value_or(""), node.span(), 0);
    }

    // The value of `module.name`, following re-exports to the defining module.
    std::optional<LiteralConst> constant(const std::string& module, const std::string& name, const SourceSpan& use,
                                         int depth) {
        const std::string what = "'" + module + "." + name + "'";
        if (depth > 64) {
            error("re-export chain too deep resolving " + what + " in a conditional import condition", use);
            return std::nullopt;
        }
        auto outline_it = outlines_.find(module);
        if (outline_it != outlines_.end()) {
            for (const natpy::frontend::ModuleVar& var : outline_it->second.variables) {
                if (var.name != name) continue;
                if (var.literal_final_value.has_value()) return var.literal_final_value;
                error(what + " cannot be used in a conditional import condition: only 'Final' int/bool "
                             "variables initialized with a direct int or bool literal are compile-time constants",
                      use);
                return std::nullopt;
            }
            if (state_[module] == 1) {
                error("cyclic conditional import: resolving " + what +
                          " needs the conditional imports of '" + module + "', which are still being selected",
                      use);
                return std::nullopt;
            }
            select_module(module);
            for (const natpy::frontend::ImportDecl& imp : outline_it->second.imports) {
                if (imp.kind != ImportKind::FromImport) continue;
                for (const natpy::frontend::ImportedSymbol& sym : imp.symbols) {
                    if (sym.alias.value_or(sym.name) == name) return constant(imp.module, sym.name, use, depth + 1);
                }
            }
            error("module '" + module + "' has no constant '" + name + "' for a conditional import condition", use);
            return std::nullopt;
        }
        auto ext_it = external_.find(module);
        if (ext_it != external_.end()) {
            auto v = ext_it->second.values.find(name);
            if (v != ext_it->second.values.end()) return v->second;
            auto re = ext_it->second.reexports.find(name);
            if (re != ext_it->second.reexports.end()) {
                return constant(re->second.first, re->second.second, use, depth + 1);
            }
            error(what + " is not an int/bool 'Final' literal constant usable in a conditional import condition",
                  use);
            return std::nullopt;
        }
        error("unknown module '" + module + "' in a conditional import condition", use);
        return std::nullopt;
    }

    void error(std::string message, const SourceSpan& span) {
        diagnostics_.emplace_back(Severity::Error, Stage::Graph, std::move(message), span);
    }

    std::map<std::string, ModuleOutline>& outlines_;
    const std::map<std::string, ExternalConstants>& external_;
    DiagnosticSink& diagnostics_;
    std::map<std::string, int> state_;  // 0 = pending, 1 = selecting, 2 = done
};

}  // namespace

void select_conditional_imports(std::map<std::string, ModuleOutline>& outlines,
                                const std::map<std::string, ExternalConstants>& external_modules,
                                DiagnosticSink& diagnostics) {
    Selector selector(outlines, external_modules, diagnostics);
    for (auto& [name, outline] : outlines) selector.select_module(name);
}

}  // namespace natpy::graph
