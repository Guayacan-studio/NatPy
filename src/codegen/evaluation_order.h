// evaluation_order.h -- which operands of an expression S6b evaluates ahead of it, into locals, so that they run in
// Python's order (docs/03-semantics/control-flow.md §5, "Evaluation order").
//
// CPython evaluates a call's callee/receiver, then its arguments (positional, then keyword, as written), and an
// operator's left operand before its right one. C++ leaves a function's arguments unsequenced (MSVC evaluates them
// right to left) and the operands of most operators too, and NatPy's own lowering may pass keyword arguments in
// parameter order. This decides from the typed IR alone; emit_source.cpp writes the locals.
#pragma once

#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../ir/typed_ir.h"
#include "../sema/types.h"
#include "type_mapping.h"

namespace natpy::codegen {

// What evaluating an expression may do: nothing observable (a literal, a lambda, a local no sibling rebinds), read
// state a sibling's effects could change (a field, a module variable, a rebound local), or have effects of its own (a
// call, a walrus, an operator or conversion running user code).
enum class EvalEffect { Inert, Observing, Effectful };

struct EvalFacts {
    EvalEffect effect = EvalEffect::Inert;
    // The one exception that is all an otherwise effect-free expression may add, by class and message ("*": more than
    // one).
    std::string raises;

    bool inert() const { return effect == EvalEffect::Inert && raises.empty(); }
    void merge(const EvalFacts& o);
};

// Whether the order in which these expressions are evaluated shows: one with effects beside any other that is not
// inert, or two that raise different exceptions.
bool order_shows(const std::vector<EvalFacts>& facts);

// One operand of an expression, in Python's order.
struct Operand {
    const natpy::ir::TypedNode* node = nullptr;
    // The local it is evaluated into ahead of the expression (ownership-ir.md §4). `Borrowed`: the pointer of a handle
    // that nothing the rest of the expression runs releases (S5.8 did not pin it) and that the expression only
    // dereferences. `Given`: the value, which its one reader takes. `Held`: the value.
    enum class Temporary : uint8_t { None, Held, Given, Borrowed };
    Temporary temporary = Temporary::None;
    bool hoist() const { return temporary != Temporary::None; }
    // Whatever Python evaluates before it, in this expression, is in a local or cannot tell: statements its own value
    // needs may run ahead of the expression too.
    bool leads = false;
};

class EvaluationOrder {
public:
    // `names_class`: whether a Name denotes a class rather than a variable. `reads_hoisted_storage`: whether a
    // subscript is emitted as an unchecked read of a region's hoisted storage (refcount-elision.md Phase 3c).
    // `evaluated`: whether the statement being written already evaluated an expression into a local.
    EvaluationOrder(const natpy::sema::ResolvedInterface& own, const AnnotationContext& ctx,
                    std::function<bool(const natpy::ir::TypedNode&)> names_class,
                    std::function<bool(const natpy::ir::TypedNode&)> reads_hoisted_storage,
                    std::function<bool(const natpy::ir::TypedNode&)> evaluated)
        : own_(own), ctx_(ctx), names_class_(std::move(names_class)),
          reads_hoisted_storage_(std::move(reads_hoisted_storage)), evaluated_(std::move(evaluated)) {}

    // `rebound`: the locals a sibling expression assigns with a walrus.
    EvalFacts facts(const natpy::ir::TypedNode& n, const std::set<std::string>& rebound) const;
    // A raising expression counts as one with effects.
    EvalEffect effect(const natpy::ir::TypedNode& n, const std::set<std::string>& rebound) const;

    // The operands `node` evaluates first and unconditionally, with what to do about each; empty when it has none or
    // its shape is not one this knows. `awaits_ahead`: every operand that awaits goes into a local, the last one to run
    // too, since the C++ of `node` puts its operands where no `co_await` can stand.
    std::vector<Operand> operands(const natpy::ir::TypedNode& node, bool awaits_ahead) const;

private:
    std::vector<const natpy::ir::TypedNode*> slots(const natpy::ir::TypedNode& node) const;
    bool computes_numbers(const natpy::ir::TypedNode& call) const;
    bool receiver_is_sequenced(const natpy::ir::TypedNode& call) const;
    bool unpinned_handle_read(const natpy::ir::TypedNode& n) const;
    Operand::Temporary temporary(const natpy::ir::TypedNode& n, bool rebinds) const;

    const natpy::sema::ResolvedInterface& own_;
    const AnnotationContext& ctx_;
    std::function<bool(const natpy::ir::TypedNode&)> names_class_;
    std::function<bool(const natpy::ir::TypedNode&)> reads_hoisted_storage_;
    std::function<bool(const natpy::ir::TypedNode&)> evaluated_;
};

// A non-nullable Python `int` or `bool` / `float` / any of them: not a native `cython.*` scalar, an enum or a class.
bool is_python_int_operand(const std::optional<natpy::sema::ResolvedType>& t);
bool is_python_float_operand(const std::optional<natpy::sema::ResolvedType>& t);
inline bool is_python_float_or_int(const std::optional<natpy::sema::ResolvedType>& t) {
    return is_python_float_operand(t) || is_python_int_operand(t);
}

// A name, a literal (a signed number included) or a tuple display of them.
bool is_side_effect_free_leaf(const natpy::ir::TypedNode& n);

// `len(x)` of a builtin container or a str, which only reads its size.
bool reads_length(const natpy::ir::TypedNode& call);

// The zero-argument `super()` call: never a value of its own, always consumed by the `super().<x>` around it.
bool is_super_zero_arg_call_ast(const natpy::frontend::AstNode* expr);

// Whether a container display carries a PEP 448 `*src`/`**src` entry (checker.cpp's Unpack nodes, collections.md §10).
// Whether evaluating `n` awaits.
bool contains_await(const natpy::ir::TypedNode& n);

bool display_has_unpack(const natpy::ir::TypedNode& node);

// The strings `a`, `b`, `c`, ... of `a + b + c + ...`, which is built in one go; empty when `n` is no sum of plain `str`s.
std::vector<const natpy::ir::TypedNode*> str_sum_leaves(const natpy::ir::TypedNode& n);

// `[x, y] * n` through the builtin list's own `__mul__` over an `int`: built in one go, without the short list first.
bool repeats_list_literal(const natpy::ir::TypedNode& node);

// The outermost walruses of `node`, in order: not one nested in another's value, nor one in a lambda, which binds the
// lambda's own scope.
void collect_embedded_named_exprs(const natpy::ir::TypedNode& node, std::vector<const natpy::ir::TypedNode*>& out);

// Adds the target of every walrus in `node` (nested ones included, lambdas skipped) to `out`.
void add_walrus_targets(const natpy::ir::TypedNode& node, std::set<std::string>& out);

// Whether comparing two values of type `id` may call a user's `__eq__`/`__lt__`, its own or an element's.
bool compares_with_user_code(const natpy::sema::TypeId& id);

}  // namespace natpy::codegen
