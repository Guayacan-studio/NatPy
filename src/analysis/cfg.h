// cfg.h -- a per-function control-flow graph over one TypedFunctionBody,
// for the refcount-elision pass (docs/04-compiler-internals/refcount-elision.md).
//
// The CFG is built from the *raw* CPython AST reachable through each
// TypedNode's `ast` back-pointer, not the typed children: the raw tree has
// total, well-documented coverage of every Name / Attribute / Call shape,
// whereas which sub-expressions become typed children varies by checker
// branch. Resolved types come from a side map (AstNode* -> TypedNode*) the
// caller supplies.
//
// Basic-block "instructions" are an ordered list of Events -- a read or a
// definition of a *reference-typed* local (or parameter). Non-reference
// values (ints, value types, control predicates) produce no events; they are
// irrelevant to refcount lowering. Edges model structured control flow
// (If/While/For/Try/Break/Continue/Return/Raise) plus the exception edges
// that make backward liveness sound in the presence of `try`
// (refcount-elision.md, "Exception edges are load-bearing").
#pragma once

#include <cstdint>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace natpy::frontend {
class AstNode;
}
namespace natpy::ir {
struct TypedNode;
struct TypedFunctionBody;
}
namespace natpy::sema {
struct ResolvedFunction;
}

namespace natpy::analysis {

// The syntactic position a Read sits in -- what the value flows into.
// Drives Phase 2's "is this an ownership sink" test, the escape helper, and
// Phase 3/4's "used only through `->`" cursor/borrow test.
enum class ReadRole : uint8_t {
    Plain,            // an operator operand, condition, `is` check, ...
    MethodReceiver,   // the `x` in `x.method(...)` -- a bare `x->method()` site
    AttrBase,         // the `x` in `x.attr` (load or store) -- a bare `x->attr` site
    SubscriptBase,    // the `x` in `x[i]` -- a bare `x->__getitem__`/`operator[]` site
    AssignRHS,        // the whole RHS of `name = <read>` (a move sink; not an escape)
    ReturnValue,      // inside a `return` value expression (a move sink AND an escape)
    StoreRHS,         // the RHS of `obj.f = <read>` / `a[i] = <read>` (an escape)
    ContainerElement, // an element of a list/set/dict/tuple literal, or an
                      // arg to append/add/insert/... (a move sink AND an escape)
    CallArg,          // a positional/keyword argument to a call (a move sink;
                      // Phase 4 decides per-callee whether it also escapes)
    ClosureCapture,   // captured by value into a nested def/lambda (an escape)
    IterSource,       // the iterable of a `for` statement -- only ever read through
                      // `->len()`/`->getitem()`/`->__iter__()`, never retained
    Identity,         // an operand of `is` / `is not`: only the pointer is compared
};

// A read position that only ever dereferences the handle (`x->...`) or compares its pointer, so a
// bare `T*` is a drop-in for the owning `Ref<T>` there.
inline bool is_deref_only_role(ReadRole r) {
    return r == ReadRole::MethodReceiver || r == ReadRole::AttrBase || r == ReadRole::SubscriptBase ||
           r == ReadRole::IterSource || r == ReadRole::Identity;
}

// A read or a (re)definition of a named reference value at one AST site.
// `var` is the source-level name; SSA construction (ssa.h) refines this into
// versioned values. A parameter's implicit definition at function entry is a
// Def event whose `site` is null.
struct Event {
    enum class Kind : uint8_t { Read, Def };
    Kind kind = Kind::Read;
    const natpy::frontend::AstNode* site = nullptr;  // the Name node; null for a param's entry def
    std::string var;
    // For a Def: the AST node whose value is bound (the RHS expr, the `for`
    // iterable's element, ...) -- null when not applicable. For a Read: null.
    const natpy::frontend::AstNode* def_value = nullptr;
    ReadRole role = ReadRole::Plain;  // Read only
    const natpy::frontend::AstNode* statement = nullptr;  // Read only: the statement being evaluated
    bool repeated = false;  // Read only: evaluated once per item of a comprehension, which the CFG shows as one read
};

struct BasicBlock {
    std::vector<Event> events;
    std::vector<uint32_t> succ;
    std::vector<uint32_t> pred;
    bool is_exit_normal = false;    // falls off the end / `return`
    bool is_exit_abnormal = false;  // reached only by an in-flight exception
    // Debug label (e.g. "entry", "if.then", "while.body", "try.handler0").
    std::string label;
};

struct LivenessResult;

// Opt-in extras a consumer other than the refcount-elision pass can ask the
// builder for. Every option defaults off, and with all of them off the CFG is
// bit-identical to what that pass has always seen.
struct CfgOptions {
    // Also emit a Def event for every `<receiver>.<attr> = ...` store, named
    // "<receiver>.<attr>" and collected in FunctionCfg::field_def_names --
    // deliberately NOT merged into ref_names, so SSA/liveness/escape keep
    // seeing exactly the reference locals they always have. Used by the
    // definite-field-initialization analysis over `__init__`
    // (definite_init.h).
    bool track_receiver_field_defs = false;
    // Also emit a Read event, named "<receiver>.<attr>", for every load of
    // `<receiver>.<attr>` (a field or property read, or the `<receiver>.<m>`
    // of a method call, recorded after the call's arguments). A store's own
    // target is not a read. Used with track_receiver_field_defs by the
    // definite-field-initialization analysis.
    bool track_receiver_field_reads = false;
};

struct FunctionCfg {
    std::string qualified_name;
    std::vector<BasicBlock> blocks;
    uint32_t entry = 0;
    // Source names that denote a reference-typed (Ref<T>/NullableRef<T>)
    // local or parameter in this function -- the universe the analysis
    // versions and tracks. Everything else is invisible to the CFG.
    std::vector<std::string> ref_names;
    // Parameter names in declaration order that are reference-typed (a
    // subset of ref_names); their entry Def sits in the entry block.
    std::vector<std::string> ref_param_names;
    // Every name declared `global` or `nonlocal` anywhere in the function's source, nested defs and
    // lambdas included. Such a name is never in ref_names (its binding is not this frame's to move
    // from), yet a parameter of the same spelling still reaches a nested closure by capture, so the
    // borrowed-parameter pass must read this set and keep that parameter Owned.
    std::vector<std::string> shared_names;
    // "<receiver>.<attr>" for every receiver-field store the builder saw,
    // when CfgOptions::track_receiver_field_defs was set. Kept separate from
    // ref_names on purpose -- see CfgOptions.
    std::vector<std::string> field_def_names;

    // A readable multi-line dump (blocks, edges, events) for the
    // NATPY_DUMP_REFCOUNT debug path and the e2e analysis test. When `live`
    // is given, a read that is a true last use is tagged ` LAST`.
    std::string dump(const LivenessResult* live = nullptr) const;
};

// Builds the CFG for `body`. `rf` (may be null) supplies the parameter list;
// `types` maps a raw AST node to its TypedNode so the builder can tell a
// reference-typed name from any other. `receiver_name` is the method's
// `self`/`cls` spelling (empty for a free/static function) -- it is a
// reference value too, defined at entry.
FunctionCfg build_function_cfg(const natpy::ir::TypedFunctionBody& body,
                               const natpy::sema::ResolvedFunction* rf,
                               const std::string& receiver_name,
                               const std::unordered_map<const natpy::frontend::AstNode*,
                                                        natpy::ir::TypedNode*>& types,
                               const CfgOptions& options = {});

// The lambdas, nested `def`s and bound-method reads of `body` that never outlive the call of `body` that creates
// them, by AST node (refcount-elision.md "Escape helper"). Anything not proven is left out.
std::unordered_set<const natpy::frontend::AstNode*> closures_within_frame(const natpy::ir::TypedFunctionBody& body,
                                                                          const natpy::sema::ResolvedFunction* rf,
                                                                          const std::string& receiver_name);

}  // namespace natpy::analysis
