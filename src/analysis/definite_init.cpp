#include "definite_init.h"

#include <algorithm>
#include <functional>
#include <set>
#include <string>
#include <unordered_map>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/ast.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"
#include "cfg.h"

namespace natpy::analysis {

namespace {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::ir::TypedFunctionBody;
using natpy::ir::TypedModule;
using natpy::ir::TypedNode;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedField;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;
using natpy::sema::TypeCategory;

void index_typed_nodes(TypedNode& tn, std::unordered_map<const AstNode*, TypedNode*>& out) {
    if (tn.ast != nullptr) {
        out.emplace(tn.ast, &tn);
    }
    for (TypedNode& c : tn.children) {
        index_typed_nodes(c, out);
    }
}

const ClassInterface* find_class(const std::map<std::string, ResolvedInterface>& interfaces,
                                 const natpy::sema::TypeId& id) {
    auto mit = interfaces.find(id.module);
    if (mit == interfaces.end()) {
        return nullptr;
    }
    auto cit = mit->second.classes.find(id.name);
    return cit == mit->second.classes.end() ? nullptr : &cit->second;
}

// Whether a field of type `t` starts out holding a sentinel that nothing may
// observe, so leaving it unassigned is a real defect rather than the
// documented deterministic empty state (classes-inheritance.md §4a).
//
// The bar is deliberately "unsafe sentinel", not "CPython would raise
// AttributeError". CPython raises for an `int` field read early too, but its
// empty state here is a legitimate `0` that the spec already promises, and
// flagging it would reject a large amount of correct code -- including much
// of the stdlib -- for no safety gain. `depth` bounds the recursion through
// a self-referential value-type shape.
bool empty_state_is_unsafe(const ResolvedType& t, const std::map<std::string, ResolvedInterface>& interfaces,
                           int depth = 0) {
    if (depth > 8) {
        return false;
    }
    // `T | None` and any other optional slot: `None` is a real value of the
    // field's own type.
    if (t.nullable) {
        return false;
    }
    // An unbounded type parameter is substituted per instantiation; the
    // instantiating class's own fields carry the check instead.
    if (t.is_type_param) {
        return false;
    }
    // A fixed-shape tuple has no natural zero of its own -- and may hold a
    // reference component, whose empty state is a null handle.
    if (t.id.module.empty() && t.id.name == "tuple") {
        return true;
    }
    // An empty std::function traps when invoked.
    if (t.id.module.empty() && t.id.name == "Callable") {
        return true;
    }
    if (t.category == TypeCategory::Reference || t.category == TypeCategory::Interface) {
        // A non-nullable Ref<T>'s empty state is the tag-gated null handle
        // (nullability.md), which crashes on dereference.
        return true;
    }
    const ClassInterface* ci = find_class(interfaces, t.id);
    if (ci == nullptr) {
        return false;  // int/float/bool and any other flat primitive: a real zero.
    }
    if (ci->enum_kind != natpy::sema::EnumKind::None) {
        // A plain Enum starts at its first declared member; an IntEnum/
        // StrEnum erases to its underlying primitive. Only the StrEnum case
        // lands on a reference, and it is caught by the category test above.
        return false;
    }
    if (ci->is_value_type) {
        // Member-wise empty: unsafe exactly when one of its own members is.
        for (const ResolvedField& f : ci->fields) {
            if (empty_state_is_unsafe(f.type, interfaces, depth + 1)) {
                return true;
            }
        }
        return false;
    }
    return false;
}

// A `@property` whose setter does nothing but assign straight through to one
// backing field -- `self.<prop> = e` then counts as a Def of that field.
// Mirrors emit_source.cpp's backing_field_for_simple_property_setter; this
// codebase duplicates such small lookups per pipeline stage rather than
// sharing a header between codegen and the analyses.
std::optional<std::string> simple_setter_backing_field(const ClassInterface& ci, const std::string& prop_name,
                                                       const TypedModule& typed) {
    for (const natpy::sema::PropertyInfo& p : ci.properties) {
        if (p.name != prop_name || !p.setter.has_value() || *p.setter >= ci.methods.size()) {
            continue;
        }
        auto bit = typed.functions.find(ci.name + "." + ci.methods[*p.setter].name);
        if (bit == typed.functions.end()) {
            return std::nullopt;
        }
        const std::vector<TypedNode>& stmts = bit->second.body.children;
        if (stmts.size() != 1 || stmts[0].ast == nullptr || stmts[0].ast->kind() != "Assign") {
            return std::nullopt;
        }
        const std::vector<natpy::frontend::AstValue>& targets = stmts[0].ast->list("targets");
        if (targets.size() != 1 || !targets[0].is_node()) {
            return std::nullopt;
        }
        const AstNode& tgt = targets[0].as_node();
        if (tgt.kind() != "Attribute") {
            return std::nullopt;
        }
        const AstNode* base = tgt.child("value");
        if (base == nullptr || base->kind() != "Name" ||
            base->string_field("id").value_or("") != bit->second.receiver_name) {
            return std::nullopt;
        }
        return tgt.string_field("attr").value_or("");
    }
    return std::nullopt;
}

// Every field a setter body assigns anywhere, at any depth. A setter the
// simple-pass-through test above rejects still writes *something*, and the
// analysis cannot follow it -- so a `self.<prop> = e` statement suppresses
// the check for each of those fields rather than risking a false error.
void collect_self_field_stores(const AstNode& n, const std::string& receiver, std::set<std::string>& out) {
    const std::string& k = n.kind();
    if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda") {
        return;
    }
    std::function<void(const AstNode&)> note_target = [&](const AstNode& tgt) {
        if (tgt.kind() == "Tuple" || tgt.kind() == "List") {
            for (const natpy::frontend::AstValue& e : tgt.list("elts")) {
                if (e.is_node()) note_target(e.as_node());
            }
            return;
        }
        if (tgt.kind() == "Starred" && tgt.child("value") != nullptr) return note_target(*tgt.child("value"));
        if (tgt.kind() != "Attribute") {
            return;
        }
        const AstNode* base = tgt.child("value");
        if (base != nullptr && base->kind() == "Name" && base->string_field("id").value_or("") == receiver) {
            out.insert(tgt.string_field("attr").value_or(""));
        }
    };
    if (k == "Assign") {
        for (const natpy::frontend::AstValue& tv : n.list("targets")) {
            if (tv.is_node()) {
                note_target(tv.as_node());
            }
        }
    } else if (k == "AnnAssign" || k == "AugAssign") {
        if (const AstNode* tgt = n.child("target"); tgt != nullptr) {
            note_target(*tgt);
        }
    }
    for (const auto& [field_name, value] : n.fields()) {
        (void)field_name;
        if (value.is_node()) {
            collect_self_field_stores(value.as_node(), receiver, out);
        } else if (value.is_list()) {
            for (const natpy::frontend::AstValue& v : value.as_list()) {
                if (v.is_node()) {
                    collect_self_field_stores(v.as_node(), receiver, out);
                }
            }
        }
    }
}

bool calls_super_post_init(const TypedNode& n) {
    const AstNode* func = n.ast != nullptr && n.ast->kind() == "Call" ? n.ast->child("func") : nullptr;
    if (func != nullptr && func->kind() == "Attribute" && func->string_field("attr").value_or("") == "__post_init__") {
        return true;
    }
    return std::any_of(n.children.begin(), n.children.end(), calls_super_post_init);
}

struct Finding {
    std::string field;
    const AstNode* site = nullptr;  // null for the end of the body
};

// A field one of the class's own methods reads through its receiver: the method, the read.
struct MemberRead {
    std::string method;
    const AstNode* site = nullptr;
};

// What calling `<receiver>.<member>` (a method call, or a property read through its getter) reads of the
// class's own fields, transitively through further `<receiver>.<member>` uses, keyed by field. A method
// that also assigns a field anywhere is assumed to assign it before reading it, so the field is not counted;
// a member this module has no body for (inherited from another module) reads nothing as far as this pass
// knows.
class MemberReadSummaries {
public:
    MemberReadSummaries(const ClassInterface& ci, const std::string& class_name, const TypedModule& typed)
        : ci_(ci), class_name_(class_name), typed_(typed) {}

    bool is_property(const std::string& member) const {
        for (const natpy::sema::PropertyInfo& p : ci_.properties) {
            if (p.name == member) {
                return true;
            }
        }
        return false;
    }

    const std::map<std::string, MemberRead>& of(const std::string& member) {
        auto it = cache_.find(member);
        if (it != cache_.end()) {
            return it->second;
        }
        std::map<std::string, MemberRead>& out = cache_[member];  // empty while in progress: breaks recursion
        const std::string method = method_for(member);
        auto bit = method.empty() ? typed_.functions.end() : typed_.functions.find(class_name_ + "." + method);
        if (bit == typed_.functions.end() || bit->second.receiver_name.empty()) {
            return out;
        }
        const std::string& receiver = bit->second.receiver_name;
        std::set<std::string> stores;
        std::vector<const AstNode*> loads;
        std::vector<std::string> members;
        for (const TypedNode& st : bit->second.body.children) {
            if (st.ast != nullptr) {
                collect_self_field_stores(*st.ast, receiver, stores);
                collect_loads(*st.ast, receiver, loads, members);
            }
        }
        std::map<std::string, MemberRead> result;
        for (const AstNode* load : loads) {
            std::string attr = load->string_field("attr").value_or("");
            if (stores.count(attr) == 0 && is_own_field(attr)) {
                result.emplace(attr, MemberRead{member, load});
            }
        }
        for (const std::string& m : members) {
            for (const auto& [field, read] : of(m)) {
                if (stores.count(field) == 0) {
                    result.emplace(field, read);
                }
            }
        }
        cache_[member] = std::move(result);
        return cache_[member];
    }

private:
    const ClassInterface& ci_;
    const std::string& class_name_;
    const TypedModule& typed_;
    std::map<std::string, std::map<std::string, MemberRead>> cache_;

    bool is_own_field(const std::string& name) const {
        return std::any_of(ci_.fields.begin(), ci_.fields.end(), [&](const ResolvedField& f) { return f.name == name; });
    }

    // The method a `<receiver>.<member>` use runs: the method itself, or a property's getter.
    std::string method_for(const std::string& member) const {
        for (const natpy::sema::PropertyInfo& p : ci_.properties) {
            if (p.name == member) {
                return p.getter < ci_.methods.size() ? ci_.methods[p.getter].name : std::string();
            }
        }
        for (const ResolvedFunction& m : ci_.methods) {
            if (m.name == member && !m.is_static && !m.is_classmethod) {
                return m.name;
            }
        }
        return {};
    }

    // Every `<receiver>.<attr>` load in `n` (`loads`), and every member it uses as a method or property
    // (`members`). Store targets are not loads; nested defs and lambdas run later, if at all.
    void collect_loads(const AstNode& n, const std::string& receiver, std::vector<const AstNode*>& loads,
                       std::vector<std::string>& members, bool callee = false) const {
        const std::string& k = n.kind();
        if (k == "FunctionDef" || k == "AsyncFunctionDef" || k == "Lambda" || k == "ClassDef") {
            return;
        }
        if (k == "Attribute") {
            const AstNode* base = n.child("value");
            const AstNode* ctx = n.child("ctx");
            const bool is_load = ctx == nullptr || ctx->kind() == "Load";
            if (is_load && base != nullptr && base->kind() == "Name" && base->string_field("id").value_or("") == receiver) {
                std::string attr = n.string_field("attr").value_or("");
                if (is_own_field(attr)) {
                    loads.push_back(&n);
                } else if (callee || is_property(attr)) {
                    // A bare `<receiver>.method` (a bound-method value) runs nothing; only its call, or a property's
                    // getter, reads what the member reads.
                    members.push_back(attr);
                }
            }
        }
        if (k == "AugAssign") {
            // `<receiver>.f += v` reads `f` although its target is a store.
            if (const AstNode* tgt = n.child("target"); tgt != nullptr && tgt->kind() == "Attribute") {
                const AstNode* base = tgt->child("value");
                if (base != nullptr && base->kind() == "Name" && base->string_field("id").value_or("") == receiver &&
                    is_own_field(tgt->string_field("attr").value_or(""))) {
                    loads.push_back(tgt);
                }
            }
        }
        for (const auto& [field_name, value] : n.fields()) {
            const bool is_callee = k == "Call" && field_name == "func";
            if (value.is_node()) {
                collect_loads(value.as_node(), receiver, loads, members, is_callee);
            } else if (value.is_list()) {
                for (const natpy::frontend::AstValue& v : value.as_list()) {
                    if (v.is_node()) {
                        collect_loads(v.as_node(), receiver, loads, members);
                    }
                }
            }
        }
    }
};

}  // namespace

bool check_definite_field_init(const TypedModule& typed,
                               const std::map<std::string, ResolvedInterface>& interfaces,
                               DiagnosticSink& diagnostics) {
    auto own = interfaces.find(typed.dotted_name);
    if (own == interfaces.end()) {
        return true;
    }
    bool ok = true;

    const natpy::sema::ClassLookup lookup = [&](const natpy::sema::TypeId& id) { return find_class(interfaces, id); };
    // The methods that finish a new object: each class's `__init__`, and a dataclass's `__post_init__` for the fields
    // its synthesized `__init__` leaves to it (dataclasses.md §6a).
    struct Finisher {
        const std::string& class_name;
        const ClassInterface& ci;
        std::string method;
    };
    std::vector<Finisher> finishers;
    for (const auto& [name, interface] : own->second.classes) {
        if (interface.is_interface || interface.is_protocol) {
            continue;
        }
        finishers.push_back({name, interface, "__init__"});
        if (interface.dataclass.present && typed.functions.count(name + ".__init__") == 0) {
            finishers.push_back({name, interface, "__post_init__"});
        }
    }
    for (const auto& [class_name, ci, method] : finishers) {
        const bool post_init = method == "__post_init__";
        std::vector<ResolvedField> fields = ci.fields;
        if (post_init) {
            fields.clear();
            for (const ResolvedField& f : natpy::sema::dataclass_fields(ci, lookup)) {
                if (!f.init && !f.has_default) {
                    fields.push_back(f);
                }
            }
        }
        auto bit = typed.functions.find(class_name + "." + method);
        if (post_init && bit == typed.functions.end() && natpy::sema::dataclass_post_init(ci, lookup) == nullptr) {
            for (const ResolvedField& f : fields) {
                if (!empty_state_is_unsafe(f.type, interfaces)) {
                    continue;
                }
                ok = false;
                diagnostics.emplace_back(Severity::Error, Stage::Check,
                                         "field '" + f.name + "' of dataclass '" + class_name +
                                             "' has init=False and no default, so a '__post_init__' must assign it",
                                         f.span);
            }
        }
        if (bit == typed.functions.end()) {
            continue;
        }
        const TypedFunctionBody& body = bit->second;
        if (body.receiver_name.empty()) {
            continue;
        }

        // The fields whose empty state nothing may observe.
        std::set<std::string> own_field_names;
        std::vector<std::string> required;
        // An inherited field is assigned where `super().__post_init__()` is called.
        if (post_init && calls_super_post_init(body.body)) {
            fields.erase(std::remove_if(fields.begin(), fields.end(),
                                        [&](const ResolvedField& f) {
                                            return std::none_of(ci.fields.begin(), ci.fields.end(),
                                                                [&](const ResolvedField& g) { return g.name == f.name; });
                                        }),
                         fields.end());
        }
        for (const ResolvedField& f : fields) {
            own_field_names.insert(f.name);
            // A class-body value initializes the field before `__init__` runs (emit_header.cpp's trivial
            // constructor); a `default_factory` only runs in a synthesized dataclass `__init__`, never here.
            if (f.has_default && !f.has_default_factory && (!f.default_cell.empty() || !ci.dataclass.present)) {
                continue;
            }
            if (empty_state_is_unsafe(f.type, interfaces)) {
                required.push_back(f.name);
            }
        }
        if (required.empty()) {
            continue;
        }

        const ResolvedFunction* rf = nullptr;
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name == method) {
                rf = &m;
            }
        }

        // A `self.<prop> = e` statement assigns whatever its setter assigns:
        // the backing field for a simple pass-through setter, and -- for any
        // other setter, whose body this pass will not follow -- every field
        // it mentions, so a real write is never mistaken for a missing one.
        std::map<std::string, std::string> property_writes;  // prop -> backing field
        std::set<std::string> opaque_setter_fields;
        for (const natpy::sema::PropertyInfo& p : ci.properties) {
            if (!p.setter.has_value() || *p.setter >= ci.methods.size()) {
                continue;
            }
            if (std::optional<std::string> backing = simple_setter_backing_field(ci, p.name, typed)) {
                property_writes[p.name] = *backing;
                continue;
            }
            auto sit = typed.functions.find(class_name + "." + ci.methods[*p.setter].name);
            if (sit == typed.functions.end()) {
                continue;
            }
            for (const TypedNode& st : sit->second.body.children) {
                if (st.ast != nullptr) {
                    collect_self_field_stores(*st.ast, sit->second.receiver_name, opaque_setter_fields);
                }
            }
        }
        for (const std::string& f : opaque_setter_fields) {
            required.erase(std::remove(required.begin(), required.end(), f), required.end());
        }
        if (required.empty()) {
            continue;
        }

        std::unordered_map<const AstNode*, TypedNode*> types;
        index_typed_nodes(const_cast<TypedNode&>(body.body), types);
        CfgOptions options;
        options.track_receiver_field_defs = true;
        options.track_receiver_field_reads = true;
        FunctionCfg cfg = build_function_cfg(body, rf, body.receiver_name, types, options);

        std::map<std::string, size_t> slot;
        for (size_t i = 0; i < required.size(); ++i) {
            slot[body.receiver_name + "." + required[i]] = i;
        }
        // A property whose setter assigns straight through: writing the
        // property is writing its backing field.
        for (const auto& [prop, backing] : property_writes) {
            auto it = slot.find(body.receiver_name + "." + backing);
            if (it != slot.end()) {
                slot[body.receiver_name + "." + prop] = it->second;
            }
        }

        const size_t n = required.size();
        const std::vector<bool> all_set(n, true);
        // Forward must-analysis: `in[b]` is the intersection over the
        // predecessors' `out`, `out[b]` adds every Def the block performs.
        // The entry block starts empty; every other block starts optimistic
        // so a loop back-edge converges downward rather than upward.
        std::vector<std::vector<bool>> in_set(cfg.blocks.size(), all_set);
        std::vector<std::vector<bool>> out_set(cfg.blocks.size(), all_set);
        in_set[cfg.entry].assign(n, false);

        bool changed = true;
        for (int round = 0; changed && round < 64; ++round) {
            changed = false;
            for (size_t b = 0; b < cfg.blocks.size(); ++b) {
                std::vector<bool> cur;
                if (b == cfg.entry) {
                    cur.assign(n, false);
                } else if (cfg.blocks[b].pred.empty()) {
                    cur.assign(n, false);  // unreachable: nothing is known
                } else {
                    cur = all_set;
                    for (uint32_t p : cfg.blocks[b].pred) {
                        for (size_t i = 0; i < n; ++i) {
                            cur[i] = cur[i] && out_set[p][i];
                        }
                    }
                }
                if (cur != in_set[b]) {
                    in_set[b] = cur;
                    changed = true;
                }
                for (const Event& e : cfg.blocks[b].events) {
                    if (e.kind != Event::Kind::Def) {
                        continue;
                    }
                    auto it = slot.find(e.var);
                    if (it != slot.end()) {
                        cur[it->second] = true;
                    }
                }
                if (cur != out_set[b]) {
                    out_set[b] = cur;
                    changed = true;
                }
            }
        }

        // A read of a required field -- directly, or inside a method or property getter `__init__` calls --
        // while some path into it has not assigned the field yet: the read sees the null sentinel.
        const std::string prefix = body.receiver_name + ".";
        MemberReadSummaries summaries(ci, class_name, typed);
        std::set<std::string> reported_reads;
        auto report_read = [&](const std::string& field, const AstNode* site, const MemberRead* via) {
            if (!reported_reads.insert(field).second) {
                return;
            }
            ok = false;
            std::string message = "field '" + field + "' of class '" + class_name + "' is read before '" + method + "' assigns it";
            if (via != nullptr) {
                message += ": '" + via->method + "' reads it";
            }
            message += " -- its empty state is a sentinel no read may observe; assign it first";
            diagnostics.emplace_back(Severity::Error, Stage::Check, message,
                                     site != nullptr ? site->span() : natpy::diagnostics::SourceSpan{});
            if (via != nullptr && via->site != nullptr) {
                diagnostics.emplace_back(Severity::Note, Stage::Check, "'" + field + "' is read here", via->site->span());
            }
        };
        for (size_t b = 0; b < cfg.blocks.size(); ++b) {
            if (cfg.blocks[b].pred.empty() && b != cfg.entry) {
                continue;  // unreachable
            }
            std::vector<bool> cur = in_set[b];
            for (const Event& e : cfg.blocks[b].events) {
                if (e.kind == Event::Kind::Def) {
                    if (auto it = slot.find(e.var); it != slot.end()) {
                        cur[it->second] = true;
                    }
                    continue;
                }
                if (e.var.rfind(prefix, 0) != 0) {
                    continue;
                }
                const std::string member = e.var.substr(prefix.size());
                // A property name is in `slot` for its setter's sake; reading it runs the getter.
                if (auto it = slot.find(e.var); it != slot.end() && property_writes.count(member) == 0) {
                    if (!cur[it->second]) {
                        report_read(required[it->second], e.site, nullptr);
                    }
                    continue;
                }
                // A bare `<receiver>.method` (AttrBase) is a bound-method value, not a call: it reads nothing yet,
                // like the lambda that wraps the same call. A property access (also AttrBase) runs its getter.
                if (e.role == ReadRole::AttrBase && !summaries.is_property(member)) {
                    continue;
                }
                for (const auto& [field, read] : summaries.of(member)) {
                    auto fit = slot.find(prefix + field);
                    if (fit != slot.end() && !cur[fit->second]) {
                        report_read(field, e.site, &read);
                    }
                }
            }
        }

        // The earliest offending checkpoint per field, in block order.
        std::map<std::string, Finding> findings;
        auto note = [&](size_t i, const AstNode* site) {
            if (findings.count(required[i]) != 0) {
                return;
            }
            findings[required[i]] = Finding{required[i], site};
        };

        for (size_t b = 0; b < cfg.blocks.size(); ++b) {
            if (cfg.blocks[b].pred.empty() && b != cfg.entry) {
                continue;  // unreachable
            }
            if (!cfg.blocks[b].is_exit_normal) {
                continue;
            }
            for (size_t i = 0; i < n; ++i) {
                if (!in_set[b][i]) {
                    note(i, nullptr);
                }
            }
        }

        for (const auto& [field_name, f] : findings) {
            ok = false;
            std::string message = "field '" + field_name + "' of class '" + class_name +
                                  "' is not assigned on every path through '" + method + "' -- it has no default "
                                  "and its empty state is a sentinel no read may observe, so assign it on "
                                  "every path or give it a 'T | None' type";
            // The body Block node carries no AST of its own; fall back to
            // the first statement, so the diagnostic still points into the
            // right file and `__init__`.
            const AstNode* span_node = f.site;
            if (span_node == nullptr) {
                span_node = body.body.ast;
            }
            if (span_node == nullptr && !body.body.children.empty()) {
                span_node = body.body.children.front().ast;
            }
            diagnostics.emplace_back(Severity::Error, Stage::Check, message,
                                     span_node != nullptr ? span_node->span() : natpy::diagnostics::SourceSpan{});
        }
    }
    return ok;
}

}  // namespace natpy::analysis
