#include "ownership_verify.h"

#include <map>
#include <set>
#include <string>

#include "operand_use.h"
#include "queries.h"

namespace natpy::analysis {
namespace {

using natpy::ir::TypedAnnotations;
using natpy::ir::TypedNode;
using natpy::ir::TypedNodeKind;
using natpy::sema::ResolvedType;
using natpy::sema::TypeCategory;
using Use = TypedAnnotations::Use;

std::string name_of(const TypedNode& n) {
    return n.kind == TypedNodeKind::Name ? n.ast->string_field("id").value_or("") : "";
}

bool is_load(const TypedNode& n) {
    const natpy::frontend::AstNode* ctx = n.ast->child("ctx");
    return ctx == nullptr || ctx->kind() == "Load";
}

// A statement whose operands all run once, in one C++ statement.
bool is_simple_statement(const TypedNode& n) {
    switch (n.kind) {
        case TypedNodeKind::Assign:
        case TypedNodeKind::AnnAssign:
        case TypedNodeKind::Return:
        case TypedNodeKind::Yield:
        case TypedNodeKind::ExprStmt:
        case TypedNodeKind::Raise:
            return true;
        default:
            return false;
    }
}

class Verifier {
public:
    explicit Verifier(natpy::diagnostics::DiagnosticSink& sink) : sink_(sink) {}

    void run(const TypedNode& body) {
        cursors_.clear();
        collect_cursors(body);
        visit(body, nullptr, nullptr);
    }
    bool ok() const { return ok_; }

private:
    void collect_cursors(const TypedNode& n) {
        if (n.annotations.storage != TypedAnnotations::Storage::Owned) {
            const natpy::frontend::AstNode& target = n.kind == TypedNodeKind::NamedExpr ? n.ast->node("target") : *n.ast;
            cursors_.insert(target.string_field("id").value());
        }
        for (const TypedNode& c : n.children) collect_cursors(c);
    }

    static void count_reads(const TypedNode& n, std::map<std::string, int>& reads) {
        if (n.kind == TypedNodeKind::Name && is_load(n)) ++reads[name_of(n)];
        for (const TypedNode& c : n.children) count_reads(c, reads);
    }

    void visit(const TypedNode& n, const TypedNode* parent, const TypedNode* grandparent) {
        const TypedAnnotations& a = n.annotations;
        if (a.gives_up()) moved(n, parent, grandparent);
        if (a.use != Use::Value) used(n, parent);
        if (a.deref_borrow_read && a.pin_read) report(n, "is both lent and pinned");
        if (is_simple_statement(n)) {
            reads_.clear();
            for (const TypedNode& c : n.children) count_reads(c, reads_);
            in_statement_ = true;
        }
        for (const TypedNode& c : n.children) visit(c, &n, parent);
        if (is_simple_statement(n)) in_statement_ = false;
    }

    void moved(const TypedNode& n, const TypedNode* parent, const TypedNode* grandparent) {
        const TypedAnnotations& a = n.annotations;
        if (n.kind != TypedNodeKind::Name) return report(n, "is moved, and is no variable");
        if (a.pin_read) report(n, "is both moved and pinned");
        const std::optional<ResolvedType>& stored = a.narrowed_from.has_value() ? a.narrowed_from : n.type;
        if (is_value(stored) && !stored->is_generator) {
            report(n, "is moved, and is no handle");
        }
        if (cursors_.count(name_of(n)) != 0) report(n, "is moved out of a variable that owns nothing");
        if (in_statement_ && reads_[name_of(n)] > 1) report(n, "is moved in a statement that reads it again");
        if (a.consume != TypedAnnotations::Consume::Return) return;
        const bool returned = parent != nullptr && (parent->kind == TypedNodeKind::Return ||
                                                    (parent->kind == TypedNodeKind::Attribute && grandparent != nullptr &&
                                                     grandparent->kind == TypedNodeKind::Return));
        if (!returned || a.narrowed_from.has_value() || !a.conversions.empty()) report(n, "is no returned variable");
    }

    void used(const TypedNode& n, const TypedNode* parent) {
        const TypedNodeKind by = parent != nullptr ? parent->kind : TypedNodeKind::Other;
        const bool reads_object = by == TypedNodeKind::Call || by == TypedNodeKind::Subscript;
        const bool reads_whole = by == TypedNodeKind::Call || by == TypedNodeKind::Compare || by == TypedNodeKind::ListExpr ||
                                 by == TypedNodeKind::SetExpr || by == TypedNodeKind::TupleExpr || by == TypedNodeKind::DictExpr;
        if (n.annotations.use == Use::Object) {
            if (!reads_object) report(n, "is dereferenced by an expression that reads no object");
            if (!n.type.has_value() || !is_handle_type(*n.type)) report(n, "is dereferenced, and is no handle");
        } else if (!reads_whole) {
            report(n, "is taken whole by an expression that takes nothing");
        }
    }

    void report(const TypedNode& n, const std::string& what) {
        ok_ = false;
        const std::string name = name_of(n);
        sink_.emplace_back(natpy::diagnostics::Severity::Error, natpy::diagnostics::Stage::Check,
                           "internal error: the value " + (name.empty() ? std::string() : "of '" + name + "' ") + what +
                               "; please report it to the NatPy project",
                           n.span);
    }

    natpy::diagnostics::DiagnosticSink& sink_;
    std::set<std::string> cursors_;      // of the function being checked
    std::map<std::string, int> reads_;   // of the statement being checked
    bool in_statement_ = false;
    bool ok_ = true;
};

}  // namespace

bool verify_ownership(const natpy::ir::TypedModule& module, natpy::diagnostics::DiagnosticSink& sink) {
    Verifier verifier(sink);
    verifier.run(module.top_level);
    for (const auto& [name, body] : module.functions) verifier.run(body.body);
    for (const auto& [ast, value] : module.default_values) verifier.run(value.value);
    return verifier.ok();
}

}  // namespace natpy::analysis
