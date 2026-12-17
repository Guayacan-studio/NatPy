#include "conditional_imports.h"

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
        for (const AstValue& a : stmt.list("names")) {
            if (!a.is_node()) continue;
            std::string name = a.as_node().string_field("name").value_or("");
            b.symbols[a.as_node().string_field("asname").value_or(name)] = {module, name};
        }
    } else if (stmt.kind() == "Import") {
        for (const AstValue& a : stmt.list("names")) {
            if (!a.is_node()) continue;
            std::string module = a.as_node().string_field("name").value_or("");
            b.modules[a.as_node().string_field("asname").value_or(module)] = module;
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
        AstValue* body_value = outline.ast.get_mutable("body");
        if (body_value != nullptr && body_value->is_list()) {
            std::vector<AstValue>& body = body_value->as_list_mutable();
            bool has_block = false;
            for (const AstValue& v : body) has_block = has_block || (v.is_node() && v.as_node().kind() == "If");
            if (has_block) {
                Bindings bindings;
                std::vector<AstValue> spliced;
                for (AstValue& v : body) {
                    if (!v.is_node()) {
                        spliced.push_back(std::move(v));
                        continue;
                    }
                    const std::string& kind = v.as_node().kind();
                    if (kind == "If") {
                        std::vector<AstValue> chosen;
                        take_arm(v.as_node_mutable(), bindings, chosen);
                        for (AstValue& c : chosen) {
                            natpy::frontend::extract_import_statement(c.as_node(), outline, diagnostics_);
                            spliced.push_back(std::move(c));
                        }
                        continue;
                    }
                    if (kind == "Import" || kind == "ImportFrom") record_bindings(v.as_node(), bindings);
                    spliced.push_back(std::move(v));
                }
                body = std::move(spliced);
                outline.fp_out = natpy::frontend::compute_outline_fingerprint(outline);
            }
        }
        state_[module] = 2;
    }

private:
    // Evaluates `if_node`'s condition and moves the selected arm's statements
    // (nested blocks flattened the same way) into `out`.
    void take_arm(AstNode& if_node, Bindings& bindings, std::vector<AstValue>& out) {
        const AstNode* test = if_node.child("test");
        if (test == nullptr) return;
        std::optional<LiteralConst> cond = eval(*test, bindings);
        if (!cond.has_value()) return;
        AstValue* arm = if_node.get_mutable(truthy(*cond) ? "body" : "orelse");
        if (arm == nullptr || !arm->is_list()) return;
        for (AstValue& v : arm->as_list_mutable()) {
            if (!v.is_node()) continue;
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
            if (std::optional<int64_t> i = node.int_field("value")) return LiteralConst{*i, false};
            return std::nullopt;
        }
        if (kind == "UnaryOp") {
            const AstNode* op = node.child("op");
            const AstNode* operand = node.child("operand");
            if (op == nullptr || operand == nullptr) return std::nullopt;
            std::optional<LiteralConst> v = eval(*operand, bindings);
            if (!v.has_value()) return std::nullopt;
            if (op->kind() == "Not") return make_bool(!truthy(*v));
            if (op->kind() == "USub") return LiteralConst{-v->value, false};
            return std::nullopt;
        }
        if (kind == "BoolOp") {
            bool is_and = node.child("op") != nullptr && node.child("op")->kind() == "And";
            std::optional<LiteralConst> last;
            for (const AstValue& v : node.list("values")) {
                if (!v.is_node()) continue;
                last = eval(v.as_node(), bindings);
                if (!last.has_value()) return std::nullopt;
                if (truthy(*last) != is_and) return last;
            }
            return last;
        }
        if (kind == "Compare") {
            const AstNode* left_node = node.child("left");
            if (left_node == nullptr) return std::nullopt;
            std::optional<LiteralConst> left = eval(*left_node, bindings);
            if (!left.has_value()) return std::nullopt;
            const std::vector<AstValue>& ops = node.list("ops");
            const std::vector<AstValue>& rhs = node.list("comparators");
            for (std::size_t i = 0; i < ops.size() && i < rhs.size(); ++i) {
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
        if (kind == "Attribute") {
            std::string attr = node.string_field("attr").value_or("");
            std::string dotted;
            for (const AstNode* base = node.child("value"); base != nullptr; base = base->child("value")) {
                if (base->kind() == "Name") {
                    dotted = base->string_field("id").value_or("") + (dotted.empty() ? "" : "." + dotted);
                    break;
                }
                dotted = base->string_field("attr").value_or("") + (dotted.empty() ? "" : "." + dotted);
            }
            auto it = bindings.modules.find(dotted);
            if (it == bindings.modules.end()) {
                error("'" + dotted + "' in a conditional import condition must be a module imported earlier with "
                      "'import'",
                      node.span());
                return std::nullopt;
            }
            return constant(it->second, attr, node.span(), 0);
        }
        return std::nullopt;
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
                if (imp.kind != ImportKind::FromImport || imp.implicit) continue;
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
