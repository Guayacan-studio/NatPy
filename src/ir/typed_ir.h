// typed_ir.h -- S5's output artifact: the Typed Module IR (see
// docs/04-compiler-internals/pipeline.md "S5 -- Body type-check and
// lowering").
//
// Design choice, mirroring ast.h's own rationale (see that file's header
// comment): rather than one C++ class per statement/expression AST kind
// (which would mean ~40 more types on top of the ~100+ AstNode kinds), a
// single generic `TypedNode` represents any statement or expression S5
// produced a typed view of. A `TypedNode` carries:
//   - `kind`       -- a small closed enum bucketing the AST shape (enough
//                     for S6 to dispatch on without re-deriving it from the
//                     original AstNode's string kind on every visit);
//   - `ast`        -- a back-pointer into the *original* AstNode (owned by
//                     the ModuleOutline the checker was run over -- see
//                     checker.h). The CPython AST is never mutated
//                     (pipeline.md S5's own contract), so anything this IR
//                     doesn't explicitly carry (literal values, identifier
//                     spellings, operator kind, ...) is still one pointer
//                     hop away instead of being duplicated into every
//                     TypedNode;
//   - `type`       -- the expression's ResolvedType (nullopt for statements
//                     and for expressions whose type this phase could not
//                     determine -- e.g. an unresolved builtin call. S6
//                     should treat "no type" as "this phase made no lowering
//                     decision here", never as an error signal by itself:
//                     diagnostics are the error channel);
//   - `annotations`-- a small variant-shaped side table (TypedAnnotations)
//                     for the lowering decisions pipeline.md's S5 bullet
//                     list asks for (call-binding plans, narrowed reads,
//                     closure captures, box/unbox points, augmented-assign
//                     expansion, division kind). Using one struct with
//                     optional members -- rather than yet another
//                     std::variant of per-decision node subtypes -- keeps a
//                     single TypedNode able to carry more than one kind of
//                     decision at once (e.g. a Call node has both a
//                     CallBindingPlan *and* may itself be a box point) and
//                     keeps S6's traversal code from needing a big
//                     kind-dispatch switch just to reach the payload.
//   - `children`   -- the typed sub-nodes in source order (a block's
//                     statements, a BinOp's left/right, a Call's
//                     callee+args, ...). Which children exist and what they
//                     mean is governed by `kind` (documented per case
//                     below), exactly the same "the shape is a convention,
//                     not a type" trade-off ast.h/outline.h already made.
//
// Nothing downstream consumes this yet (S6/codegen is Phase 6); the shape
// here is deliberately "reasonable and documented", not load-bearing. Widen
// it freely when Phase 6 discovers it needs more.
#pragma once

#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/ast.h"
#include "../sema/types.h"

namespace natpy::sema {
struct ResolvedFunction;
}  // namespace natpy::sema

namespace natpy::ir {

// The closed set of shapes a TypedNode can take. Coarser than AstNode's
// free-form kind string -- S6 dispatches on this, and falls back to
// `ast->kind()` (via the `ast` back-pointer) for anything bucketed into
// `Other`.
enum class TypedNodeKind {
    // --- statements ---
    Block,       // children = statements, in order (a function/method body,
                 // an if/for/while/try suite, the module top level)
    FunctionDef,  // children = [Block body]; the function's own ResolvedFunction
                  // lives in the owning module's ResolvedInterface, looked up by
                  // name -- not duplicated here
    ClassDef,     // children = [FunctionDef ...] (methods only; fields are
                  // already fully described by ClassInterface)
    Assign,       // children = [target expr, value expr]
    AnnAssign,    // children = [target expr, value expr?] (value omitted if
                  // the source had no initializer, e.g. `x: int` alone)
    AugAssign,    // children = [target expr, value expr]; see
                  // TypedAnnotations::augmented_op for the expansion
    Return,       // children = [value expr]? (empty children = bare `return`)
    Yield,        // children = [value expr] (control-flow.md §3: `yield
                  // <expr>` used as a bare statement -- `Expr(value=Yield(
                  // value=...))` in CPython's own AST shape). Lowers to
                  // `co_yield <expr>;`. A bare `yield` (no value) and `yield`
                  // used anywhere but as a standalone statement (an
                  // assignment target/`x = yield y`, `yield from`, ...) are
                  // explicitly out of scope (`.send()`/two-way
                  // communication, generator delegation) -- sema/checker.cpp
                  // diagnoses those rather than producing a Yield node with
                  // no children.
    If,           // children = [test expr, then Block, else Block?]
    While,        // children = [test expr, body Block, else Block?]
    For,          // children = [iter expr, target expr, body Block, else Block?]
    Assert,       // children = [test expr, msg expr?]
    Try,          // children = [body Block, ...handler Blocks, else Block?, finally Block?]; a handler Block's
                  // `type` is the class its `as` name is bound with (a tuple's members' nearest common class)
    ExprStmt,     // children = [value expr] (a bare expression statement)
    Pass, Break, Continue, Raise,  // best-effort leaves; children unused (Raise: [exc expr]?)
    Delete,  // `del <target>[, <target>...]` (plan-properties.md Phase C).
             // children = one typed target per `del` target, in source
             // order, each with its own kind preserved:
             //   - an `Attribute` target (e.g. `del c.age`) is a typed
             //     Attribute node whose children[0] is the typed base
             //     expression and whose `ast` back-pointer is the Attribute
             //     node (the property name lives in its `attr` field) --
             //     codegen lowers it to `base->__natpy_del_<attr>();`;
             //   - a `Name` target (`del x`) is a typed Name node -- codegen
             //     emits nothing (the checker already removed the local);
             //   - any other target shape is still typed (so nested
             //     expressions are walked) but emits nothing.
    EmitCpp,      // `__emit_cpp__("raw text")` (docs/04-compiler-internals/
                  // cpp-glue.md): a compiler-primitive statement recognized
                  // by sema/checker.cpp. children unused; `ast` points at the
                  // original `Expr(Call(...))` node -- codegen pulls the
                  // literal string constant back out of `ast`'s Call's first
                  // arg and emits it verbatim, bypassing normal expression
                  // codegen entirely.

    // --- expressions ---
    EmitCppExpr,  // `__emit_cpp__[T]("raw C++ expr")` (docs/04-compiler-
                  // internals/cpp-glue.md part B): the generic-signature,
                  // per-expression form -- recognized by sema/checker.cpp's
                  // type_of_call (the Subscript-callee branch), which
                  // resolves `T` (trusted verbatim, same spirit as
                  // `typing.cast`) as this node's `type`. children unused;
                  // `ast` points at the whole `Call(func=Subscript(Name(
                  // '__emit_cpp__'), T), args=[Constant(str)])` node --
                  // codegen pulls the literal string constant back out of
                  // `ast`'s first arg and splices it verbatim as a C++
                  // *expression* (not a statement) at this position. The
                  // bare, unsubscripted `__emit_cpp__("text")` statement
                  // form is unrelated -- see the `EmitCpp` statement kind
                  // above.
    Name, Constant, BinOp, BoolOp, UnaryOp, Compare, Call, Keyword, Attribute,
    // `func(*args, **kwargs)` -- the wrapper body's forwarding call
    // (function-decorators.md §6): the *only* legal call through the
    // decorator template's `Callable[P, R]` parameter. children unused;
    // `ast` points at the Call node. `type` is the wrapper's opaque `R`.
    // Codegen resolves the `func` / `args` / `kwargs` parameter names from
    // the wrapper template's own ResolvedFunction and emits
    // `func(__args, __kwargs)`.
    ForwardingCall,
    Subscript, ListExpr, TupleExpr, DictExpr, SetExpr, Lambda, IfExp,
    // A PEP 448 unpacking entry of a container display (collections.md
    // §10): `*src` among a `[...]`/`(...)`/`{...}` display's elements (`ast`
    // = the Starred node), or `**src` among a dict display's entries (`ast`
    // = nullptr: CPython's Dict node has a None key there and `src` as the
    // entry's value). children = [typed source expression]. `type` is the
    // element type one iteration contributes -- the key type on a dict
    // entry's key slot -- or, for a fixed-shape tuple source, its first
    // slot's (checker.cpp's unpack_element_types lists every slot). A dict
    // `**src` entry's value slot is a childless Unpack carrying just the
    // mapping's value type; codegen only reads the key slot's source.
    Unpack,
    // A `Slice` node (`a:b:c` inside a `Subscript`, e.g. `s[a:b:c]`).
    // children = up to three typed sub-expressions in fixed lower/upper/step
    // order, each present only when that bound was actually written; `ast`
    // still points at the real `Slice` node, whose own `lower`/`upper`/`step`
    // fields tell codegen which of the (up to 3) children is which (a bound
    // can be any `int`-typed expression -- a literal, a name, an attribute
    // access, a call, arithmetic, ...). `type` is unset (there is no
    // first-class NatPy `slice` value type to declare a variable of) --
    // this node exists purely so its bounds get real typed children rather
    // than falling through to Other with no children at all.
    SliceExpr,
    // Comprehensions (control-flow.md §4). children are flat and order-
    // significant, re-zipped against a re-walk of `ast`'s own `generators`
    // list at emission time (mirrors DictExpr's flat key/value convention
    // above): for each generator in source order, [iter, target, if0, if1,
    // ...], followed by the comprehension's own result expression(s) --
    // `elt` for ListComp/SetComp, `key` then `value` for DictComp. A fresh
    // checker scope is pushed for the whole node (unlike a bare `for`
    // statement's target, which leaks into the enclosing function scope by
    // this checker's existing convention) so the generator target(s) never
    // leak into the enclosing scope, matching real Python's comprehension
    // scoping.
    ListComp, DictComp, SetComp,
    JoinedStr,  // an f-string (CPython's JoinedStr node). children = the
                // typed inner expression of each FormattedValue segment, in
                // source order (literal Constant text segments contribute no
                // child -- S6 re-walks the AST's `values` list directly to
                // interleave literal text with these typed argument
                // expressions and any format_spec text; see emit_source.cpp's
                // emit_joined_str). No separate FormattedValue TypedNodeKind:
                // a FormattedValue never appears as a TypedNode on its own,
                // only as one of this node's children (its inner `value`
                // expr, already typed like any other expression).

    StrFormat,  // `"<literal>".format(...)` (strings.md §8). children = the call's
                // args (positional, then keyword values), then one accessor chain per
                // field (see StrFormatPlan). `ast` = the Call.

    NamedExpr,  // `(name := value)`; children = [typed value expr]. `ast`
                // points at the NamedExpr node -- the target name is read
                // off it directly (`ast->child("target")`) rather than
                // duplicated onto TypedNode, matching how `For`'s own target
                // is recovered from `ast` elsewhere in this codebase. The
                // node's own `type` is the value expression's type (a
                // NamedExpr evaluates to the assigned value, same as
                // Python). See checker.cpp's type_expr and emit_source.cpp's
                // emit_named_expr.

    Other,  // anything not modeled above; `ast` still points at the real node
};

// One resolved call argument slot (see sema/binding.h -- this mirrors
// BindingPlan but is the IR-facing copy so typed_ir.h doesn't need to
// depend on binding.h, only on the AST node shape it already depends on).
struct CallBindingPlan {
    // One entry per parameter of the resolved callee, in declaration order.
    // nullptr = the parameter received no argument and keeps its C++
    // default (functions-and-calls.md §3 step 6).
    std::vector<const natpy::frontend::AstNode*> args_in_param_order;
    // How many of the leading entries above are non-null when scanned from
    // the end -- i.e. the count S6 should actually emit as C++ arguments
    // (trailing omitted-defaulted parameters are dropped, §3 step 6/7).
    size_t emitted_count = 0;
    // True if this call has a receiver expression (an instance method call,
    // `obj.method(...)`) that isn't itself one of args_in_param_order.
    bool has_receiver = false;

    // `*args`/`**kwargs` collection (functions-and-calls.md §8; mirrors
    // sema/binding.h's BindingPlan -- see there for why the collected slot's
    // own args_in_param_order entry is always nullptr). Set only when the
    // resolved callee declares the corresponding parameter.
    std::optional<size_t> vararg_param_index;
    std::vector<const natpy::frontend::AstNode*> vararg_args;
    // Parallel to `vararg_args` -- mirrors sema/binding.h's BindingPlan::
    // vararg_is_spread: true at index `i` iff that entry is a call-site
    // `*expr` spread (its stored AstNode is the spread sequence expression
    // itself, not a single element) rather than a plain collected argument.
    std::vector<bool> vararg_is_spread;
    // Set only when the vararg parameter's declared per-element type
    // (`ResolvedParam::variadic_element_type`) still carries a bare,
    // unsubstituted function type parameter (a generic `*args: T`/
    // `*iterables: Iterable[T]`) -- the concrete, call-site-specific
    // substitution of that type, inferred from the first collected
    // argument's own resolved type (checker.cpp's type_and_bind_args).
    // codegen's render_vararg_collection uses this instead of the bare
    // declared type when present: the declared type is shared, verbatim,
    // by every instantiation of a generic function and has no meaning
    // written out at a caller's own (non-template) scope -- functions-
    // and-calls.md §8.
    std::optional<natpy::sema::ResolvedType> vararg_concrete_element_type;
    std::optional<size_t> kwarg_param_index;
    // The `**kwargs: V` counterpart of vararg_concrete_element_type: the
    // per-value type with this call site's own (callee or receiver) type
    // arguments substituted, for render_kwarg_collection.
    std::optional<natpy::sema::ResolvedType> kwarg_concrete_value_type;
    std::vector<std::pair<std::string, const natpy::frontend::AstNode*>> kwarg_args;
    // The mapping expressions of the call's `**expr` spreads, merged into the `**kwargs` collection at run time.
    std::vector<const natpy::frontend::AstNode*> kwarg_spreads;
};

// Closure capture set attached to a `FunctionDef`/`Lambda` TypedNode that is
// nested inside another function: the enclosing-scope local names its body
// references (control-flow.md §2's "promoted to a cell" set). Best-effort
// over-approximation (any enclosing name textually referenced), not a
// precise def-use analysis.
struct ClosureCaptureInfo {
    std::vector<std::string> captured_names;
    // Names a nested `def` declares `global` in its own body (never a capture: a module variable is
    // reached by its namespace-scope name). Codegen binds them like the parameters, so an assignment
    // to one writes the module variable instead of declaring a local that shadows it.
    std::set<std::string> global_names;
};

enum class BoxAction { None, Box, Unbox };

// A sound variance instantiation coercion the checker proved is safe
// (generic-variance.md, checker.cpp's maybe_mark_variance_conversion,
// licensed by the shared src/sema/variance.h's `plan_conversion`) and codegen
// must realize as a real conversion -- never a bare C++ implicit conversion,
// since two instantiations of the same NatPy generic template (`_Iterable
// <Cat>` vs. `_Iterable<Animal>`) are unrelated C++ types with no conversion
// of their own. `to_type` is the exact declared target (generic-variance.md
// §6): codegen (emit_source.cpp's wrap_variance_view) emits
// `NatPy::rt::natpy_variance_convert<cpp_storage_type(to_type)>(static_cast<
// cpp_storage_type(from_type)>(expr))`, and that runtime dispatcher (runtime/
// include/natpy_rt/detail/variance.h) does the rest recursively -- including,
// for a differing generic-class slot, routing through the target class's own
// synthesized `G__variance_view` (emit_header.cpp's emit_variance_view) via
// its `natpy_variance_traits<G<...>>::wrap<...>` specialization. `from_type`
// is `G`'s own instantiation the value's concrete class actually derives
// (checker.cpp's `matching`, found by find_base_instantiation) -- NEVER the
// value's own concrete class (e.g. a user `CatProducer`, not `Producer
// <Cat>`): `natpy_variance_convert<TTo>`'s dispatch is driven entirely by
// TEMPLATE ARGUMENT DEDUCTION against its single function parameter, which
// only ever matches the literal pattern `G<From...>`, never a class that
// merely derives one (ordinary C++ template deduction does not look through
// a derived-to-base conversion) -- so the static_cast to `from_type` first
// is what makes that pattern actually match, the same "wrap in a static_cast
// so C++ template argument deduction succeeds" idiom emit_source.cpp's
// maybe_upcast_arg already uses for the ordinary (non-variant) case. No
// hand-written `<Name>CovariantView` adapter is looked up or needed for
// this: `maybe_mark_variance_conversion` only ever populates this annotation
// once variance.h's `view_ineligibility_reason` has already confirmed the
// target class is a sound view target (or the conversion needs no view at
// all -- a nullable lift, a numeric promotion, a value-to-object box, ...),
// so whatever shape `plan_conversion` licensed, `natpy_variance_convert` has a
// case for it.
struct VarianceConversion {
    natpy::sema::ResolvedType from_type;
    natpy::sema::ResolvedType to_type;
};

// A compile-time-parsed `str.format()` template (TypedNodeKind::StrFormat).
struct StrFormatField;
struct StrFormatPiece {
    std::string literal;                         // used when `field` is empty
    std::shared_ptr<StrFormatField> field;       // a replacement field
};
struct StrFormatField {
    size_t value_child = 0;  // index into the StrFormat node's children
    char conversion = 0;     // 0, 'r', 's', 'a'
    std::vector<StrFormatPiece> spec;  // literal text and nested fields
};
struct StrFormatPlan {
    // children[0, arg_count) are the args; synthetic Name arg_names[i] reads children[i].
    size_t arg_count = 0;
    std::vector<std::string> arg_names;
    std::vector<StrFormatPiece> pieces;
    // Owns the synthetic accessor-chain AST the chain children point into.
    std::vector<std::shared_ptr<const natpy::frontend::AstNode>> synthetic_ast;
};

// How a `Tuple`/`List` unpacking target reads its elements from the value it
// receives (tuple.md §4a). A fixed-shape `tuple[T0, ..., Tn]` value has its
// arity checked at compile time and its slots read with `std::get<I>`; any
// other unpackable value (`tuple[T, ...]`, `list[T]`, a `Sequence[T]`) is
// length-checked at runtime (CPython's ValueError) and read with
// `__getitem__`. A starred element collects what the others leave into a
// fresh `list[star_elem]`.
struct UnpackPlan {
    bool fixed = true;
    size_t value_arity = 0;  // fixed only
    std::optional<size_t> star_index;
    std::optional<natpy::sema::ResolvedType> star_elem;
};

// The side-table of lowering decisions a TypedNode may carry. Every member
// is optional/defaulted; a given TypedNode typically populates at most one
// or two of these (documented per TypedNodeKind above).
// What a call, operator, subscript or attribute access reaches (noexcept-inference.md §5): the declaring
// function's interface key, "<module>::<qname>" ("f" or "Cls.m"), and whether dispatch reaches exactly that
// implementation (static dispatch, a non-overridable method, or a final/value receiver) rather than whichever
// override the receiver's dynamic class has.
struct CalleeRef {
    enum class Kind { Function, SynthesizedDataclassCtor, TrivialCtor, LocalClosure };
    Kind kind = Kind::Function;
    std::string key;
    bool exact = false;
};

struct TypedNode;

// Refcount elision Phases 3f-3g (refcount-elision.md): what a frozen region reads once at entry.
enum class HoistKind : uint8_t { List, Bytes, ByteArray, Array };
// A sequence a region indexes, other than a bare-name list (region_hoisted_lists): a bare-name `bytes`,
// `bytearray` or stdlib `array`, or any of the four read through a chain of plain fields rooted at a frame name
// (`self.items`) that the region never stores.
struct RegionHoist {
    std::string key;  // the name, or the dotted chain ("self.items")
    HoistKind kind = HoistKind::List;
    bool writes = false;  // the region stores elements into it
    const TypedNode* base = nullptr;  // one read of the sequence inside the region, emitted at entry for its value
};
// An int index expression affine in the loop variables of a region: constants, the variables, values the region
// never changes (`inv`, emitted at entry), `+`, `-`, unary `-`, and `*` with at most one side varying.
struct AffineIndex {
    enum class Op : uint8_t { Const, Var, Inv, Add, Sub, Mul, Neg };
    Op op = Op::Const;
    int64_t value = 0;
    size_t var = 0;
    const TypedNode* inv = nullptr;
    std::shared_ptr<const AffineIndex> lhs;
    std::shared_ptr<const AffineIndex> rhs;
};
// A loop variable of a box guard: `range(start, stop)` (start null: 0) with both bounds fixed for the region.
struct BoxVar {
    const TypedNode* start = nullptr;
    const TypedNode* stop = nullptr;
};
// `index` is in `[0, len(hoist))` at every point of the box its variables span (natpy_index_box_ok).
struct IndexBoxGuard {
    std::string hoist;  // a region_hoisted_lists name or a RegionHoist key
    std::shared_ptr<const AffineIndex> index;
    std::vector<BoxVar> vars;
    std::string text;  // canonical form, for deduplication
};

struct TypedAnnotations {
    // A call whose callee is a bare `Name` that does NOT denote the builtin of that spelling: a local, or a
    // module-level function, variable, class or import binds it (checker.cpp's builtin_name_rebound_by_module).
    // Codegen and the analyses dispatch `len(x)`/`range(n)`/`list(x)`/... as builtins only when this is false.
    bool callee_name_rebound = false;
    // A `Name` naming `int`/`float`/`bool`/`object`/a runtime exception as a value: emits the runtime's class singleton.
    bool builtin_class_value = false;
    // Try node from a desugared `with`: the context manager's `__exit__` is declared `-> None`,
    // so it can never swallow an exception.
    bool with_exit_returns_none = false;
    std::optional<CallBindingPlan> call_binding;
    // A call of a nested `def` bound by parameter (control-flow.md §2): per parameter in declaration order, its
    // name and the index of its argument among the call's children, or nullopt when it takes the default the
    // `def` evaluated.
    std::optional<std::vector<std::pair<std::string, std::optional<size_t>>>> local_def_args;
    // The nested `def` a FunctionDef node declares, or a `local_def_args` call binds to: unique in its module, it
    // names the def's default holders (`__natpy_def<id>_<param>`).
    std::optional<size_t> nested_def_id;
    // A nested `def` (FunctionDef node): the parameters, in declaration order, whose defaults are this node's
    // children after the body -- evaluated where the `def` runs, as in CPython.
    std::vector<std::string> nested_def_defaults;
    // A bare function reference into a `Callable` slot with fewer parameters: the slot's arity, the function's
    // trailing parameters taking their defaults.
    std::optional<size_t> function_value_arity;
    // The checker already judged this bare function reference against its Callable slot.
    bool function_value_checked = false;
    // A ternary whose branches are callables of different signatures: the diagnostic it gets unless a Callable
    // slot adapts each branch (checker.cpp's adapt_callable_value).
    std::optional<std::string> callable_branch_mismatch;
    // Set on a `Name`/`Attribute` read that control-flow narrowing (nullability.md §4) typed
    // narrower than its declared type: this is the declared type -- the type of the storage the
    // read actually loads -- and the node's own `type` is the narrowed one. Codegen converts the
    // loaded value to the narrowed type at the read itself (unwrap, downcast, unbox or variant
    // get), never through a copy made earlier, so the read always sees the key's current value.
    std::optional<natpy::sema::ResolvedType> narrowed_from;
    // The `narrowed_from` of a `Call` node's CALLEE, when that callee is a narrowed read of a
    // `Callable[...] | None` key (`if self.__on_click is not None: self.__on_click(x)`). A callee
    // never becomes a typed child of its own Call node, so its narrowing rides here instead.
    std::optional<natpy::sema::ResolvedType> callee_narrowed_from;
    std::optional<ClosureCaptureInfo> closure;
    // A lambda, nested `def` or bound method proven not to outlive the function that creates it (S5.5,
    // refcount-elision.md "Escape helper"): it reads `self` through the frame's own pointer. False means it owns.
    bool closure_within_frame = false;
    BoxAction box_action = BoxAction::None;
    std::optional<VarianceConversion> variance_conversion;

    // Operator/dunder resolution (BinOp, Compare, UnaryOp, Subscript
    // __getitem__/__setitem__): the resolved dunder method name (e.g.
    // "__add__", "__radd__", "__eq__"), and whether it was resolved in
    // reflected form (right operand's __r*__, operands' argument order
    // flips at emission -- operators-dunders.md §3).
    std::optional<std::string> resolved_dunder;
    bool dunder_reflected = false;
    // A BinOp/AugAssign whose resolved dunder is `@overload`-declared
    // (functions-and-calls.md §11): the selected overload's parameter type,
    // when the other operand must be converted to it for C++ overload
    // resolution to pick that same overload (see overload_arg_cast).
    std::optional<natpy::sema::ResolvedType> dunder_other_cast;

    // A Call bound to an `@overload`-declared function/method
    // (functions-and-calls.md §11): the index into ResolvedFunction::overloads
    // of the overload the checker selected (the first, in declaration order,
    // whose parameters accept the argument types).
    std::optional<size_t> selected_overload;
    // An argument of such a Call whose static type differs from the selected
    // overload's parameter type in a way C++ overload ranking would weigh
    // differently from Python's (a numeric promotion, a reference upcast):
    // codegen converts it to exactly this type, so every argument is an
    // exact match for the selected C++ overload and C++ picks that one too.
    std::optional<natpy::sema::ResolvedType> overload_arg_cast;
    // The `Base | None` type of the parameter or closure result a non-null subclass value flows into: C++ needs
    // its step to `Base` spelled out.
    std::optional<natpy::sema::ResolvedType> nullable_slot_upcast;
    // Iterated expression of a `for` statement or comprehension clause whose class is iterated
    // through its own (possibly inherited) `__iter__` rather than as a compiler-known container:
    // the element type the checker resolved through that dunder with every generic base hop
    // substituted (a `class Pairs[K, V](list[tuple[K, V]])` yields `tuple[K, V]`, not its own
    // first type argument), and whether that `__iter__` is a raw generator method -- a C++
    // coroutine range iterated directly -- rather than one returning an `Iterator[T]` object.
    std::optional<natpy::sema::ResolvedType> iteration_element_type;
    bool iter_dunder_is_generator = false;
    // An explicit `__getitem__` call on a builtin container (a
    // subclass's `super().__setitem__(key, values)`) whose key is a `slice`: CPython's own
    // container dunders take a slice there (typeshed spells them as overloads), so the call
    // lowers to the container's native slice operation named here ("getitem"/"setitem"/"delitem").
    std::optional<std::string> native_item_call;
    // A fixed tuple's `count`/`index` call (05-stdlib/tuple.md §1): children are the receiver, then
    // the arguments; codegen lowers it to natpy_tuple_count/natpy_tuple_index.
    std::optional<std::string> fixed_tuple_method;
    // Set on a native list[T]/_VarTuple[T]/str subscript's own KEY node (checker.cpp's
    // check_native_index_key) when the key's static type is neither `int`/`bool` nor `slice`
    // but is a genuine `SupportsIndex`-implementing class: the native `getitem`/`setitem`/
    // `delitem(int64_t)` overloads take a plain `int64_t`, so codegen calls the key's own
    // `__index__()` first rather than passing the `Ref<T>` handle straight through (which
    // has no viable C++ overload at all -- AGENTS.md's "every C++ error is a NatPy bug" rule).
    bool native_index_via_dunder = false;
    // The same kind of key when it is a native (`cython.*`) integer: converted through natpy_native_index.
    bool native_integer_index = false;
    // The method a call binds to and emits when it is not the one its source spelling names: a one-argument
    // `dict.pop(key)` is bound to the stdlib's `_natpy_pop_required`, which raises `KeyError` as CPython's does.
    std::optional<std::string> method_name_override;

    // Division-kind marker for a BinOp whose op is Div/FloorDiv
    // (operators-dunders.md §5): true = '/' (float division), false = '//'
    // (floor division). Only meaningful when set (see `division_marked`).
    bool is_float_div = false;
    bool division_marked = false;

    // A numeric literal that adopts its native (`cython.*`) operand partner's type in arithmetic
    // (primitives.md §2.1): codegen renders it in that type (`2.0f`) rather than as `int64_t`/`double`.
    std::optional<natpy::sema::ResolvedType> literal_native_type;
    // An AugAssign's `x OP y` result type when it is a native scalar: a statement carries no type
    // of its own, and emit_binop computes a native operator in its result type.
    std::optional<natpy::sema::ResolvedType> aug_native_result_type;
    // A `-> None` callable flowing into a `Callable[..., _NoneType]` slot (generics.md §7a): codegen
    // wraps it to return a default-constructed value of this type.
    std::optional<natpy::sema::ResolvedType> none_result_value;
    // A None-typed value that is not the literal -- a `-> None` call's, a name bound to one -- flowing into a
    // nullable slot (checker.cpp's place_none_values): codegen evaluates it and yields `natpy_none`, which converts
    // to whatever nullable storage the slot has (`std::optional<T>`, `NullableRef<T>`).
    bool none_value_to_slot = false;

    // Augmented-assignment expansion (operators-dunders.md §4): the
    // equivalent binary operator spelling (e.g. "+") that `x OP= y`
    // expands to (`x = x OP y`), and whether an in-place dunder
    // (`__iadd__`, ...) was found on the target's type and should be
    // honored instead of the assignment fallback.
    std::optional<std::string> augmented_op;
    bool augmented_has_inplace_dunder = false;

    // `range(...)`'s CPython-shaped 1/2/3-arg constructor overload set
    // (scope-triage.md's `range` row, checker.cpp's type_of_call): set on a
    // `Call` node when it was recognized as an unshadowed call to the
    // compiler-provided `range` class specifically (not some user class of
    // the same name shadowing it -- checker.cpp checks
    // `resolver_.find_own_class("range")` before setting this, the same
    // "own-module class always wins" precedent `class_type_id_by_name`
    // already encodes elsewhere). Codegen's emit_call reads this instead of
    // re-deriving the same shadow check from `fname` alone, so the two
    // stay in lockstep by construction rather than by two independently
    // re-implemented guards silently drifting apart.
    bool is_range_ctor_call = false;
    // Set on a `Call` node recognized as the builtin `slice(stop)`/`slice(start, stop[, step])`
    // constructor (checker.cpp's type_of_call; same own-module-shadowing guard as
    // is_range_ctor_call): CPython dispatches it on argument count, so emit_call fills the
    // missing bounds with `None` rather than binding positionally against the fields.
    bool is_slice_ctor_call = false;

    // Set on a `Call` node recognized as `list(<direct range(...) call>)`
    // (checker.cpp's type_of_call) -- `range` is a flat `@value_type`
    // struct with no vtable slot, so it cannot satisfy `list.__init__`'s
    // `Sequence[T]`-typed `iterable` parameter the way any other iterable
    // argument can. emit_source.cpp's emit_call reads this to lower the
    // call into a tight counting loop that constructs a real `list[int]`
    // and appends each element directly, bypassing `list.__init__`
    // entirely for this one call shape (mirrors is_range_ctor_call's own
    // "codegen reads the annotation instead of re-deriving the guard"
    // precedent).
    bool is_list_from_range_call = false;

    // `list(SomeEnum)`/`tuple(SomeEnum)`/`sorted(SomeEnum, ...)`/`reversed(SomeEnum)` -- SomeEnum
    // the CLASS itself (a `type[SomeEnum]`-typed argument), not an instance (known-gaps.md #9):
    // the `list`/`tuple`/`sorted`/`reversed` counterpart to emit_for_enum_class/
    // emit_comprehension_loops's own `for`/comprehension enum-class special case (value-vs-
    // reference.md §7). None of these builtins' ordinary argument-typing paths can accept a
    // `type[C]` argument -- `list.__init__`'s `Sequence[T]`, `sorted`'s/`reversed`'s declared
    // `_Iterable[T]` parameter, and `tuple(...)` has no general iterable-constructor form at all --
    // since the enum's `type_npy7` descriptor has no real `__iter__`/`begin()`/`end()` (it's a
    // compiler-native, statically-lowered construct, not real EnumMeta machinery). checker.cpp's
    // type_of_call recognizes this directly, ahead of each builtin's ordinary resolution, and sets
    // this (plus `enum_class_builtin_type`, the enum class's own TypeId) on the `Call` node so
    // emit_source.cpp's matching branches can materialize `ClassInterface::enum_members`
    // (declaration order) themselves, the same member list `emit_for_enum_class` already builds,
    // instead of routing through the ordinary (impossible) codegen path.
    enum class EnumClassBuiltinCall { None, List, Tuple, Sorted, Reversed };
    EnumClassBuiltinCall enum_class_builtin_call = EnumClassBuiltinCall::None;
    std::optional<natpy::sema::TypeId> enum_class_builtin_type;
    // `sorted(SomeEnum, key=..., reverse=...)` only: whether an explicit key/reverse argument was
    // given at the call site -- node.children is [0] = the typed class-reference argument (kept
    // for diagnostics/consistency only, unused by codegen), then key's typed node (if present),
    // then reverse's typed node (if present), always in that fixed order regardless of how the
    // call itself spelled them (positionally or by keyword). Mirrors `is_list_from_range_call`'s
    // own "checker sets a narrow annotation, emit_call reads it" precedent rather than
    // shoehorning this into the general CallBindingPlan machinery, which has no way to bind a
    // `type[C]` argument against `sorted`'s declared `_Iterable[T]` parameter in the first place.
    bool enum_class_sorted_has_key = false;
    bool enum_class_sorted_has_reverse = false;

    // Set on a `Call` node recognized as the 2-or-more-positional-argument
    // form of `max`/`min` (`max(a, b)`, `max(a, b, c, ...)`, and the same for
    // `min`) -- checker.cpp's type_of_call, mirroring `range`'s own CPython-
    // argc-dispatch precedent above, since an `@overload` signature must
    // share its implementation's parameter list and cannot be generic
    // (functions-and-calls.md §11), so it cannot host this
    // shape as a second `max` signature alongside the existing single-
    // iterable `def max[T](items: _Iterable[T]) -> T` in natpy_stdlib/
    // builtins.py. Only set once checker.cpp has confirmed every argument
    // shares one comparable type (numeric primitives may mix, promoting to
    // float exactly like pow()/divmod() above); emit_source.cpp's emit_call
    // reads this to lower the call into a plain `<`-chasing comparison chain
    // instead of routing through the single-iterable stdlib function.
    bool is_multi_arg_max_min_call = false;

    // Every mapping's `get(key, default)` (the `@final` `_Mapping.get`) and
    // `dict[K, V].pop(key, default)` share one stdlib declaration shape
    // (`(key, default_value: V | None = None) -> V | None`,
    // natpy_stdlib/builtins.py), so every call types as nullable -- even one
    // whose explicit, provably-non-null default guarantees a non-null result.
    // When checker.cpp's dict.get/.pop narrowing proves that, it sets this flag
    // and emit_source.cpp's `Call` case unwraps the method's `Nullable<V>`
    // return into the non-nullable V the checked type now promises. The
    // *nullable* results need no bridging: `Nullable<V>` is exactly the storage
    // a checked `V | None` renders as, whatever V is (generics.md §7).
    bool is_narrowed_dict_get_pop_call = false;

    // Set on a `Call` node recognized as `next(iterable[, default])` (checker.cpp's type_of_call).
    // NatPy has no free `next()` function in natpy_stdlib -- its iterator protocol splits
    // CPython's single `next()` into `__next__() -> bool` (advance) plus `__value__() -> T` (read
    // the current element), builtins.py's `_Iterator[T]` -- so this call shape is recognized
    // directly here, the same argc-dispatch precedent as `max`/`min`/`range` above, rather than as
    // a second declared stdlib function (which would need a real CPython-shaped `next()` this
    // compiler's split protocol can't express as ordinary Python). `next_call_has_default`
    // distinguishes the 2-arg form (returns the default, itself already merged into `node.type`,
    // once the iterable is exhausted) from the 1-arg form (raises StopIteration instead) --
    // emit_source.cpp's emit_call reads both to lower this into a `__iter__()`+`__next__()`+
    // `__value__()` IIFE.
    bool is_next_call = false;
    // A `Call` to a `cython` native function (`cast`/`sizeof`/`offsetof`/`likely`/`unlikely`/`address`),
    // spelled through the module (`cython.cast(T, x)`) or as a name imported from it (`from cython
    // import cast`): the function's name. checker.cpp dispatches by the import's origin module, so
    // codegen never decides from the spelling. children = the typed value arguments only (a
    // `cast`'s type argument is resolved, never typed as a value).
    std::optional<std::string> cython_native_call;
    // The type argument of `cython.sizeof(T)`/`cython.offsetof(T, "f")` when it names a type (no
    // value child is typed then); `cython_offsetof_field` is offsetof's field name.
    std::optional<natpy::sema::ResolvedType> cython_type_arg;
    std::optional<std::string> cython_offsetof_field;
    // A `Call` to a compiler-intrinsic stdlib function (`array.array`, `copy.deepcopy`, `dataclasses.
    // asdict/astuple/replace/is_dataclass`), resolved by import identity (checker.cpp's name_/
    // attribute_stdlib_intrinsic): the canonical function name. children = the typed value arguments.
    std::optional<std::string> stdlib_intrinsic_call;
    // A `Call` to `typing.cast(T, value)` (imported from `typing`, or the unbound name `cast`):
    // children = [value]; the node's type is the resolved `T`.
    bool is_typing_cast = false;
    // `obj.attr(args)` where `attr` is a property/field whose class defines __call__ (functions-and-calls.md §7).
    bool attr_dunder_call = false;
    bool next_call_has_default = false;

    // A `Call` decided at compile time (an `issubclass(A, B)` on two class names, a statically decided
    // `isinstance`, `callable`, `is_dataclass`): emit_call emits the literal `true`/`false`.
    std::optional<bool> constant_bool;

    // Statically dead code (functions-and-calls.md §11): an `if`/ternary test
    // built from compile-time-decided checks (constant_bool isinstance()s,
    // `not`, `and`/`or`) can make one branch unreachable, and then that
    // branch is neither checked nor emitted -- mypy does not check
    // unreachable code either, and an overload's body relies on it (the
    // `isinstance(other, X)` arm for another overload's parameter type would
    // not type-check). On an If: `dead_branch` true = the then-branch is dead
    // (children[1] is an empty Block), false = the else-branch is dead (no
    // else child); the test itself is still emitted, unless it is a
    // side-effect-free constant (then constant_bool is set on the If too, and
    // only the live branch's statements are emitted). `static_tail_unreachable`
    // marks an If that statically never falls through, which ends its
    // enclosing block's checking and emission right after it. On an IfExp
    // whose whole test is a side-effect-free constant: `dead_branch` names
    // the arm that is neither typed nor emitted (only the live arm is).
    std::optional<bool> dead_branch;
    bool static_tail_unreachable = false;

    // Set on a `Call` node recognized as `dataclasses.replace(instance,
    // **changes)` (checker.cpp's type_of_call, dataclasses.md). `changes`'
    // keyword-argument *values* are type-checked and appended to
    // `node.children` starting at index 1 (index 0 is `instance` itself);
    // this list names, in the same order, which field each of those extra
    // children overrides. emit_source.cpp's emit_call walks `instance`'s
    // class's own field list (collect_value_type_fields, type_mapping.h) in
    // constructor order and, per field, emits the matching override child's
    // expression if its name appears here, else a plain `instance->field`
    // read -- synthesizing a full constructor call with every field
    // present, exactly like dataclasses.replace()'s real semantics.
    std::optional<std::vector<std::string>> replace_kwarg_names;
    // An override of that `replace` contains a walrus, which may rebind the instance's own name.
    bool replace_override_rebinds = false;

    // Set on an `Attribute` read node that the checker typed as a
    // *bound-method value* (`c.method` -- or a property descriptor's bound
    // `__get__`, `MyClass.age.__get__` -- used as a value, not called). The
    // node's ResolvedType is a bound-method `Callable[[...params], ret]`;
    // codegen (emit_source.cpp's emit_attribute) lowers it to a
    // `std::function<R(...)>` wrapping the bound method rather than the
    // plain `base.attr`/`base->attr` field-access fallback.
    bool bound_method_value = false;

    // `C.m` read as a value through a class receiver, `m` a `@staticmethod`/`@classmethod`: a plain
    // function address (`&C::m`), no receiver bound.
    bool static_method_value = false;

    // A `@staticmethod`/`@classmethod` call through a class value that is not a bare class name
    // (`Box[int].make(...)`, `t.make(...)` with `t: type[C]`): the class, generic args included.
    std::optional<natpy::sema::TypeId> static_call_class;

    // `Base.method(obj, ...)`, an instance method called through its class with the receiver spelled out
    // (functions-and-calls.md §3.2): the class whose method runs, without virtual dispatch. children[0] is the
    // receiver (`obj`) and the arguments follow, as for a `super().method(...)` call.
    std::optional<natpy::sema::TypeId> unbound_method_class;

    // Set on an `Attribute` read node recognized as `super().<property>`
    // (a subclass property getter/setter reading the base class's own
    // property, e.g. `return super().visible`): checker.cpp's
    // type_of_attribute resolves `attr` against the enclosing class's
    // direct base (mirroring the `super().__init__(...)`/`super().<method>
    // (...)` precedent) and types the node as the property's own value
    // type. codegen (emit_source.cpp's emit_attribute) reads this to emit a
    // statically base-class-qualified getter call (`Base::__natpy_get_
    // <attr>()`, implicit `this`) instead of falling through to the plain
    // field-access fallback, which would otherwise render the literal,
    // invalid C++ `super()->attr` (`super()` never resolves to a real
    // receiver expression).
    bool super_property_access = false;

    // Set alongside `bound_method_value` when the bound method resolves to a
    // known user-class method: `"<module dotted name>::<Class>.<method>"`.
    // refcount_elision reads this to keep an address-taken method's Ref params
    // Owned -- a borrowed `T*` signature would not bind to the
    // `std::function<void(Ref<T>)>` the bound-method value is stored as.
    std::optional<std::string> bound_method_qualified_name;

    // Set on a `Name` (free function/`@staticmethod`) or `Attribute` (bound
    // method) node that names an `@overload`-declared (or union-expansion-
    // declared) function/method captured as a VALUE into a known
    // `Callable[[...], R]` slot (unions.md's Callable-capture rule): the
    // index into `ResolvedFunction::overloads` whose signature exactly
    // matches the slot (parameter types, nullability, and return type,
    // checker.cpp's select_value_overload). Codegen emits
    // `static_cast<R(*)(P...)>(&f)` for a free function/`@staticmethod`, or
    // the equivalent `R (Cls::*)(P...)` member-pointer cast for a bound
    // method's `natpy_make_bound_method`, so C++ overload
    // resolution picks the identical one signature the checker selected.
    std::optional<size_t> selected_overload_value;

    // Set on an `Attribute` read node recognized as `fn.__name__` where `fn`
    // is a bare `Name` resolving directly to a module-level function
    // declaration (not a variable/parameter holding a Callable value -- see
    // classes-inheritance.md §7's "directly-named function" carve-out).
    // Holds the literal function name; codegen emits it as a plain string
    // constant instead of evaluating `fn` as a receiver expression, since
    // NatPy function values carry no runtime name metadata to read from.
    std::optional<std::string> direct_function_name;

    // Set on an `Attribute` read node the checker recognized as a class-level
    // *enum member* access (`Color.RED` -- the receiver's static type is
    // `type[C]` and `C` is an `enum.Enum`/`IntEnum`/`StrEnum` subclass whose
    // member list contains `attr`). The node's ResolvedType is the enum class
    // itself (a value type), not a property descriptor. Enum members are
    // plain, non-static fields of the nested `type` class's singleton
    // (value-vs-reference.md §7) -- reached through `s__class__()` exactly
    // like every other class-level attribute, just as a bare field
    // (`->RED`) rather than a `->__prop_<attr>` _Property<I, V, S> descriptor,
    // since a member constant is a plain value, not a computed getter.
    bool enum_member_access = false;

    // Set on an `Attribute` read node recognized as `Color.__members__`
    // (value-vs-reference.md §7): same shape as `enum_member_access` above --
    // a plain field on the enum's `type` singleton, reached through
    // `s__class__()` -- but the node's ResolvedType is `dict[str, C]`, not
    // the enum class itself. CPython's own `EnumMeta.__members__` is a
    // non-callable attribute (a `DynamicClassAttribute` resolving to a
    // `mappingproxy`), never a method call.
    bool enum_members_dict_access = false;

    // Set on a `.value` read whose receiver is an erased `IntEnum`/`StrEnum`
    // (value-vs-reference.md §7). The accessor lowers to the RECEIVER ITSELF,
    // so this read is an identity, not a dereference -- which the CFG builder
    // has to know: left as an ordinary `AttrBase` read it would look like a
    // harmless `x->attr`, and a `return v.value` would hand out the raw handle
    // while the escape analysis believed nothing escaped.
    bool erased_enum_identity_read = false;

    // Set on an `Attribute` read node recognized as a class-body `Final[T]`
    // CONSTANT read (`Colors.gray`, where `Colors` declares `gray:
    // Final[Color] = Color(...)` in its class body -- see
    // ClassInterface::class_constants). Unlike an enum member, this is NOT a
    // field of the class's `type` singleton: it lowers to a real C++ `static
    // inline const` member of the class itself, so codegen emits a plain
    // qualified `NatPy::<mod>::Colors::gray` and discards the receiver
    // expression (which emit_name would otherwise have rendered as
    // `Colors::s__class__()`) entirely.
    bool class_constant_access = false;

    // An `Attribute` read or store of a class-body value's cell (interface.h's ResolvedField::default_cell):
    // `C.x` for a `x: ClassVar[T]` or a class-body default, and `obj.x` for a ClassVar
    // (classes-inheritance.md §4c). Codegen spells it `NatPy::<module>::<cell>()`, an lvalue, evaluating the
    // receiver only for its side effects.
    std::string class_attr_cell;
    std::string class_attr_cell_module;

    // Set on an `Attribute` read node recognized as a class-body PEP-695
    // `type X = <value>` alias read (`cls.AP` inside a @classmethod,
    // `GridBase.AP` externally -- see ClassInterface::type_aliases). Holds
    // the aliased class's own TypeId (C in `type[C]`, e.g. `_GridBaseAP` for
    // `type AP = _GridBaseAP`). The node's own ResolvedType is the bare
    // `type[C]` value shape (same as a bare class name used as a value), so
    // a further `.member` off this read (`cls.AP.row`) is picked up by the
    // ordinary `type[C]`-keyed enum-member/class-constant/property branches
    // in type_of_attribute, unchanged. Like class_constant_access, the
    // receiver expression is discarded at codegen time: emit_attribute
    // re-derives `C::s__class__()` directly from this TypeId rather than
    // reading any member off the receiver (a class-body type alias has no
    // runtime representation at all, exactly like a module-level one).
    std::optional<natpy::sema::TypeId> class_type_alias_access;

    // Set on a `[...]`/`{...}` container-literal node whose TARGET type is
    // statically known (a call argument bound to a `list[Base]` parameter,
    // or an annotated assignment) and is a real supertype of what
    // bottom-up, first-element inference would otherwise have produced:
    // the element type the literal must actually be constructed with.
    // Generics are invariant, so `[Left(), Right()]` inferred as
    // `list[Left]` does not convert to `list[Base]` in C++ -- this is what
    // lets the literal be BUILT as `list[Base]` directly instead of forcing
    // the source to spell `[cast(Base, x), ...]` per element
    // (checker.cpp's retarget_container_literal; emit_source.cpp's
    // literal_element_type consults it ahead of every other rule). Unset
    // for every literal whose own bottom-up inference already agrees, so no
    // pre-existing literal changes shape.
    std::optional<natpy::sema::ResolvedType> literal_target_element_type;

    // Dict-literal counterpart of literal_target_element_type: the key / value type a `{k: v, ...}` literal must be
    // built with to satisfy its use site's `dict[K, V]`/`Mapping[K, V]` (each unset when that slot already agrees).
    std::optional<natpy::sema::ResolvedType> literal_target_key_type;
    std::optional<natpy::sema::ResolvedType> literal_target_value_type;

    // Set on an `isinstance(x, y)` `Call` node (checker.cpp's type_of_call)
    // when `y` is not a literal class-name reference (a bare class `Name`,
    // `mod.Class` `Attribute`, `Generic[Args]` `Subscript`, or `(A, B, ...)`
    // `Tuple` of those) but an ordinary *value* expression statically typed
    // `type` or `type[C]` -- a parameter/variable holding a runtime class
    // object passed around by the caller, rather than `isinstance`'s usual
    // compile-time-resolved second argument. `node.children[1]` (pushed
    // right after the operand at `children[0]`, unlike the literal-class-
    // reference shape, which pushes no second child at all) holds that typed
    // target expression. emit_source.cpp's emit_call lowers this to an NTI
    // test against the TypeInfo the target descriptor describes
    // (`NatPy::rt::natpy_isinstance_type`, object.h) instead of a test
    // spelled from a class name, which would be nonsense here since the
    // "name" isn't a type at all.
    bool isinstance_dynamic_target = false;

    // Set on an `Attribute` read node recognized as a decorator wrapper's
    // metadata read `func.__name__`/`.__qualname__`/`.__module__`/
    // `.__doc__` (function-decorators.md §10): the attribute name. `wraps`
    // is a compile-time marker, so the read lowers to a hidden
    // `__natpy_<attr>` parameter of the wrapper template, bound to the
    // decorated function's own metadata at each application -- codegen
    // renders the parameter name directly, with no runtime attribute access.
    std::optional<std::string> decorator_metadata_attr = std::nullopt;

    // Set on a `Compare` node's `==`/`!=`/`<`/`<=`/`>`/`>=` pairs when both
    // operands of that pair are reference-class-identity-comparable
    // (classes-inheritance.md: reference classes compare by identity unless
    // they define the relevant dunder; `type[C]` values too) -- the common
    // ancestor `ResolvedType` (the wider of the two along the single-
    // inheritance chain, or either side verbatim if they're the same
    // concrete type) both operands should be viewed as before invoking
    // `PythonEquator`/`PythonLess` (dunder_concepts.h), so a base class's
    // real `__eq__`/`__lt__` is honored via C++'s normal (non-virtual,
    // resolved-at-this-common-type) member lookup, falling back to pointer
    // identity when neither side declares one. checker.cpp's
    // type_of_compare rejects the comparison outright (a compile-time
    // error) when no such common ancestor exists.
    //
    // One entry per pairwise comparison in the (possibly chained) `Compare`
    // node -- index i covers `(children[i], ops[i], children[i+1])`, so a
    // plain two-operand comparison has exactly one entry and a chain
    // `a < b < c` has two, each independently possibly-unset (`nullopt`
    // when that particular pair didn't take the identity-comparable path).
    std::vector<std::optional<natpy::sema::ResolvedType>> compare_common_type;
    // Pairs compared with Python's dynamic `==` (NatPy::rt::natpy_py_eq): an `object` operand against a
    // value with no identity-comparable common class, e.g. `str`.
    std::vector<bool> compare_py_eq;
    // An ordering pair decided by a class's own comparison dunder against an operand of another type
    // (`a < 3` through `a.__lt__`, `3 < a` through the reflected `a.__gt__`, operators-dunders.md §8):
    // the dunder, whether its receiver is the pair's right operand, and the parameter the other operand
    // binds (value-vs-reference.md §4a). Emitted as a call by name -- no C++ operator of `Ref<A>` and an
    // `int` exists. One entry per pair, like compare_common_type.
    struct CompareDunder {
        std::string name;
        bool reflected = false;
        natpy::sema::ResolvedType param_type;
        natpy::sema::ParamPassing param_passing = natpy::sema::ParamPassing::ByValue;
    };
    std::vector<std::optional<CompareDunder>> compare_dunder;

    // Set on a `Call` node whose callee is a call-site explicit generic
    // instantiation (`f[T1, ...](args)` / `obj.method[T1, ...](args)`,
    // generics.md §5) of a real user-defined generic free function or
    // method -- NOT a generic-class constructor call (`Box[int](5)`, which
    // has no ResolvedFunction type params of its own to substitute and
    // never sets this) nor the `__emit_cpp__[T](...)` glue primitive. Holds
    // the explicitly-given concrete types, resolved with full category
    // information, in the same order as the callee's own
    // `ResolvedFunction::type_params`. checker.cpp's
    // `type_of_explicit_generic_call` substitutes these through the
    // callee's signature (params/return type) the same way an inferred
    // call's implicit substitution works, except driven by this explicit
    // list instead of derived from the arguments; emit_source.cpp's
    // `emit_call` reads it to render real C++ template arguments
    // (`fn<ConcreteType1, ...>(args...)`) at the call site instead of
    // relying on C++ template argument deduction.
    std::optional<std::vector<natpy::sema::ResolvedType>> explicit_call_type_args;

    // The generic signature of a `Call` whose type arguments were inferred from its arguments, not written: a free
    // function's, or a generic class's constructor returning the class. A typed slot the call flows into may choose
    // them instead (checker.cpp's retarget_inferred_call).
    std::shared_ptr<const natpy::sema::ResolvedFunction> inferred_signature;
    // A `Call` that constructs the class it names, as opposed to a function returning one.
    bool constructs_class = false;

    // Refcount elision (docs/04-compiler-internals/refcount-elision.md, S5.5).
    // Set on an expression node (usually a Name) that the ownership/borrow
    // analysis proved is a *true last use* of an owned Ref/NullableRef value
    // flowing into an ownership sink (an assignment/decl RHS, a `return`
    // value, a by-value call argument, a container element) where moving it
    // cannot change when an observably-destructible object is torn down.
    // S6b wraps the rendered expression in `std::move(...)`; the default
    // (Copy) is today's behavior. Only ever set when `-frefcount-opt` is on.
    enum class Consume { Copy, Move };
    Consume consume = Consume::Copy;

    // Refcount elision (S5.5, Phase 3). Set on an assignment/declaration node
    // whose single Name target is a fresh local that only *borrows* a
    // longer-lived reference value (a parameter) it never outlives and never
    // lets escape. S6b emits a bare `T* name = src.operator->();` -- no
    // handle, no retain, no release -- and every `name->...` read is
    // unchanged. Only ever set when `-frefcount-opt` is on.
    enum class Storage { Owned, Borrow };
    Storage storage = Storage::Owned;

    // Refcount elision (S5.5, Phase 5). Set on a `Name` read of a function-scoped reference
    // local or parameter whose storage is a `NullableRef<T>` (deferred or narrowed): the frame
    // alone binds the name (not `global`/`nonlocal`, no walrus rebinding of it anywhere in the
    // function, not a generator frame), so a pure-dereference use of it (`x.m()`, `x.f`, `x[i]`, a
    // borrowed `T*` argument) may spell the read `x.natpy_deref()` -- a null check and a raw
    // pointer, no retain/release -- instead of `x.unwrap()`. Whether the use IS a pure
    // dereference is the emitter's call, site by site. Only ever set when `-frefcount-opt` is on.
    bool deref_borrow_read = false;

    // S5.8 (store-effects.md). On a field read (`self.part`, `self.a.b`) or a module-variable read whose value the
    // rest of its expression keeps using while something it evaluates later -- an argument, an operand, the call
    // itself -- may store into that field or rebind that variable: the emitter reads it as an owning prvalue,
    // `NatPy::rt::natpy_copy(...)`, which lives until the full-expression ends (CPython's bound method holds the
    // receiver the same way). Never set on a read nothing in its expression may store.
    bool pin_read = false;
    // S5.8. On an assignment whose target lowers to a call on a receiver (`x[k] = v`, a property `x.p = v`) and
    // whose value may store into that receiver's chain: the value is evaluated into a local first, as Python
    // evaluates it before the target.
    bool assign_value_first = false;
    // S5.8. On a call of a `Callable` held in a field or a module variable (`self.on_done()`, `_handler()`) that may
    // replace it: the callee is an owning copy, so the closure it holds outlives the call.
    bool pin_callee = false;

    // On a `NamedExpr` whose target is declared `T | None` while the assigned value is a plain `T`
    // (`(cur := part)` with `cur: Part | None`): the walrus's own value has the value's type, so the
    // emitter reads the assignment back through `natpy_unwrap` (control-flow.md §5).
    bool walrus_unwrap = false;

    // Refcount elision, deferred ownership of a loop cursor (refcount-elision.md). On a `for`
    // over a list whose target is a loop cursor: the locals written only from that cursor inside
    // the body (`last = n`) and never read there. Each is shadowed by a raw `T*` for the whole
    // loop and re-owned once after it -- one retain in place of one per iteration.
    std::vector<std::string> deferred_owned_locals;
    // Refcount elision, frozen list loop (refcount-elision.md). On a `for` over a list whose body
    // provably cannot change any list (LoopBodyScan: no call that could, no subscript store, no
    // yield): the storage's begin and length are read once before the loop instead of on every
    // iteration, and each element is read without the index normalization and bounds check.
    bool list_loop_frozen = false;
    // On such an `X = <cursor>` assignment: write the raw shadow instead of `X`.
    bool deferred_borrow_store = false;
    // Refcount elision, frozen region (refcount-elision.md Phase 3c). On a `for` whose body provably
    // cannot change any list (LoopBodyScan): the list locals/parameters whose storage start and length
    // are read once before the loop (`__lb_<L>` / `__ln_<L>`), because the body indexes them.
    std::vector<std::string> region_hoisted_lists;
    // The subset of region_hoisted_lists the region also writes, element by element (`L[k] = v`, a list of plain
    // data: refcount-elision.md Phase 3c, element stores): their storage is read as a mutable `begin()`.
    std::vector<std::string> region_mutable_lists;
    // On a `L[k]` read (or a plain data `L[k] = v` store) of one of those lists inside its region: use the hoisted
    // storage. `list_index_in_range` additionally says `k` is provably in `[0, len(L))`, so the
    // negative-index normalization and the bounds check are dropped.
    bool list_index_hoisted = false;
    bool list_index_in_range = false;
    // A guarded index (refcount-elision.md Phase 3d): `k` is the target of a range loop that starts at a provable
    // `>= 0` and stops at a compile-time constant C (an int literal or the module's own `Final` int), so `k` is
    // in `[0, len(L))` whenever `C <= len(L)`. Set instead of list_index_in_range; the region tests that once.
    bool list_index_guarded = false;
    // A read `t[k]` of a fixed tuple whose `k` is the target of a range loop starting at a provable `>= 0` and stopping
    // at a compile-time constant of at most the tuple's arity (refcount-elision.md Phase 3d): no normalization, no
    // check; a homogeneous tuple's slot is read in place (`natpy_tuple_slot`).
    bool tuple_index_in_range = false;
    // Refcount elision Phase 3e, function-frozen lists. On the one statement that binds a list local to a fresh list
    // (`perm = [0] * n`, a display, a comprehension, `list(...)`) when nothing in the function can change its storage
    // or length afterwards -- it is only indexed, stored into element by element with plain data, measured with
    // `len` or iterated, and never escapes: the local's name. S6b reads its storage and length once, right after the
    // statement, for the rest of the block; `function_frozen_list_mutable` says it is stored into (a mutable `begin()`).
    std::string function_frozen_list;
    bool function_frozen_list_mutable = false;
    // The list is a display of `int`/`float`/`bool` used only through `l[k]`: it lives in a stack array instead of
    // the heap, and `l` itself is never declared (Phase 3e, stack lists).
    bool function_frozen_list_stack = false;
    // On a region `for`: the guards its guarded indexes need, `(L, C)`, one per list with the largest C. The
    // region is emitted twice behind `if (C <= __ln_L && ...)`: unchecked indexes when it holds, the ordinary
    // checked ones when it does not.
    std::vector<std::pair<std::string, int64_t>> region_len_guards;
    // On a region `for` / `while` (Phase 3f): the sequences it hoists besides region_hoisted_lists, and the index
    // guards tested once at entry, together with region_len_guards; the guarded indexes (list_index_guarded) of
    // its copy emitted when every guard holds are unchecked.
    std::vector<RegionHoist> region_hoists;
    std::vector<IndexBoxGuard> region_box_guards;
    // On a subscript reading or writing a RegionHoist: its key.
    std::string hoist_key;
    // On a range `for` inside a frozen region, or the region itself: a positive literal step, a constant stop of
    // at most 8 and a start that is constant once every enclosing such loop is unrolled (a literal, or the
    // target of one plus a literal) -- the loop is emitted with NATPY_UNROLL_FULL (refcount-elision.md Phase 3d).
    bool unroll_full = false;

    // Refcount elision (S5.5, Phase 4). On a `Call` node resolved to a
    // free function / `@staticmethod`, the callee's cross-module key
    // "<defining module>::<name>" -- the call-graph edge the borrowed-
    // parameter escape analysis follows, so it never re-implements the
    // checker's own name resolution. Absent for method calls, calls through
    // a value, and unresolved callees (each an opaque sink that keeps every
    // argument owned).
    std::optional<std::string> callee_qualified_name;
    // The checker's record of what this node reaches, for S5.7 (CalleeRef above); absent when unknown, which
    // S5.7 treats as "may throw".
    std::optional<CalleeRef> callee;
    // An Attribute read or store of a plain field (no property accessor runs).
    bool field_access = false;
    // A narrowed attribute-chain or global read with no call, yield, await or store to that field/global
    // between the narrowing and the read (noexcept-inference.md §6): its re-check cannot fail.
    bool narrow_read_clean = false;
    // S5.7: this node's own operation (children excluded) may throw; read by S5.5's CFG for exception edges.
    std::optional<bool> may_throw;

    // Set on a call argument's TypedNode when it came from a call-site
    // `*expr` spread (a `Starred` AST node) -- sema/checker.cpp's
    // type_call_arg types the Starred node's *inner* sequence expression
    // (so `.ast`/`.kind`/`.type` describe that inner expression correctly,
    // e.g. a Name node's `.ast` still has the real identifier for emit_name
    // to read), and marks this flag instead of repointing `.ast` at the
    // Starred wrapper (which would break `.ast`-dependent emission for the
    // inner expression itself). CallBindingPlan::vararg_is_spread carries
    // the same fact in parallel, index-aligned form for the ordinary
    // render_bound_args/render_vararg_collection path; this flag is what
    // the `super().<method>(*seq)` codegen branch (emit_source.cpp, which
    // has no CallBindingPlan to consult -- see its own comment) checks
    // instead, argument by argument.
    bool is_spread_arg = false;

    std::optional<StrFormatPlan> str_format;
    // `str % args` printf-style formatting (strings.md §8), set on the BinOp/AugAssign.
    bool percent_format = false;
    // The `%` left operand is a bytes/bytearray: the result is that same kind, formatted in bytes mode.
    bool percent_bytes = false;
    // `print(..., sep=, end=, flush=)`: the keyword names of the trailing children, in order.
    std::vector<std::string> print_keywords;
    // `round(x, ndigits)`: children are (x, ndigits).
    bool round_ndigits = false;
    // A fixed-shape tuple value flowing into a slot of another tuple type (tuple.md §6) -- a `tuple[T, ...]`, or a
    // fixed tuple whose slots its own do not convert to by themselves -- or a `range` into an `Iterable[int]`-like
    // one (builtins.md §3a): the type (`_VarTuple[T]`, the fixed tuple, `_RangeSequence`) the value is converted to.
    std::optional<natpy::sema::ResolvedType> to_var_tuple;
    // A BinOp dispatched to a `tuple[T, ...]` dunder whose other operand is a
    // fixed-shape tuple: that operand is converted to this type.
    std::optional<natpy::sema::ResolvedType> dunder_other_to_var_tuple;
    // `e.args` on an exception (exceptions.md §5): a `tuple[object | None, ...]`.
    bool exception_args_access = false;
    // Owns the synthetic `lambda __np_adapter_arg0, ...: <callee>(__np_adapter_arg0, ...)`
    // AST a compiler-intrinsic builtin or a class referenced as a `Callable` *value*
    // is lowered to (functions-and-calls.md §10). Carried on the resulting Lambda node --
    // whose own `ast`, and every descendant's, points into this subtree --
    // so the AST outlives S5 and stays valid for the whole of S6 emission.
    std::shared_ptr<const natpy::frontend::AstNode> intrinsic_adapter_ast;
    // `raise Cls` / `raise X from Cls` with a bare exception class (exceptions.md §5): owns the synthetic
    // zero-argument `Cls()` call the class is instantiated through; the node's own `ast` points into it.
    std::shared_ptr<const natpy::frontend::AstNode> raised_class_call_ast;
    // A tuple display flowing into a fixed-tuple slot (any slot: argument, field, element, store): the slot's
    // type, so a `None` element is spelled for the slot's own nullable storage (std::nullopt for a value type).
    std::optional<natpy::sema::ResolvedType> tuple_display_target;
    // The display's own element types differ from that slot's: its node carries the slot's type, each element is
    // converted to its slot, and the tuple is spelled with it instead of being deduced.
    bool tuple_built_at_slot = false;
    // On an unpacking's element target that already has a type (`a, b = f()`): the type of the element it receives,
    // which this node's own `box_action`/`to_var_tuple`/`variance_conversion` convert to the target's.
    std::optional<natpy::sema::ResolvedType> unpacked_from;
    // `functools.partial(f, a, kw=c)` lowered to a lambda (functions-and-calls.md §12): the names of the
    // bound values evaluated once at the `partial` call, each captured by value under that name. Child
    // `1 + i` of the Lambda node is the initializer of name `i`; the lambda body is child 0.
    std::vector<std::string> lambda_init_captures;
    // Set on a `Tuple`/`List` unpacking target -- an assignment, `for` or
    // comprehension target, at any nesting depth (control-flow.md §1b).
    std::optional<UnpackPlan> unpack;
    // Set on a `Name` leaf of a `Tuple`/`List` target that binds nothing: a `_` of a function that never
    // reads `_`, or a name the same target binds again further right (Python's last binding wins). It
    // emits no C++ (control-flow.md §1b).
    bool discarded_target = false;
    // Set on a slice of a fixed tuple whose bounds are all literals
    // (`t[1:]`, tuple.md §4): the source slots the resulting fixed tuple
    // takes, in order.
    std::optional<std::vector<size_t>> fixed_tuple_slice;
};

struct TypedNode {
    TypedNodeKind kind = TypedNodeKind::Other;
    natpy::diagnostics::SourceSpan span;
    // Resolved type for expressions; nullopt for statements and for
    // expressions this phase could not type (see header comment).
    std::optional<natpy::sema::ResolvedType> type;
    TypedAnnotations annotations;
    // Back-pointer into the (unmutated) source AST this node was derived
    // from -- see header comment. Never null for a node actually produced
    // by the checker (synthetic nodes, if any are ever introduced, are the
    // one exception and must document it locally).
    const natpy::frontend::AstNode* ast = nullptr;
    std::vector<TypedNode> children;
};

// One function or method body, typed. Keyed in TypedModule below by a
// qualified name ("free_fn" or "ClassName.method") so free functions and
// methods of the same simple name never collide.
struct TypedFunctionBody {
    std::string qualified_name;
    TypedNode body;  // kind == Block
    // The source-spelled name of the receiver parameter (a non-static
    // method's first parameter -- self/cls are a naming convention, not a
    // reserved keyword, so this is whatever the method actually wrote).
    // Empty for a free function or a static method, which have no receiver.
    std::string receiver_name;
    // Names declared `global` directly in this function's own body (checker
    // .cpp's collect_global_names, stopping descent at a nested FunctionDef/
    // Lambda -- a nested def's own `global` is that def's own concern). Used
    // by emit_source.cpp's emit_free_function/emit_method to mark_declared
    // these up front, exactly like a parameter, so a later plain `name =
    // value` assignment to one of them (declare_or_assign_name) emits a
    // bare `resolved_name(name) = value;` -- resolving via ordinary C++
    // namespace lookup to the real module-level variable -- instead of
    // declaring a fresh C++ local that shadows it for the rest of the
    // function (see checker.cpp's check_single_assign_target for the
    // matching S5 half of this fix).
    std::set<std::string> global_names;
    // Parameters whose object the body uses through an operation C++ offers only on a non-const object: a
    // `cython.libcpp` container method other than a read-only accessor, on the parameter or on a chain rooted at
    // it (`values.push_back(x)`, `values.data()`, `m[k]`, `b.items.begin()`), or `cython.address` of it. A
    // `const T&` one gets the mutable shadow copy a written parameter gets (value-vs-reference.md §4a).
    std::set<std::string> native_mutable_params;
};

// One default value's typed tree, with the annotation AST of the slot it was typed against.
struct TypedDefault {
    TypedNode value;
    const natpy::frontend::AstNode* annotation = nullptr;
};

// The per-module artifact S5 produces (pipeline.md's "Typed Module IR").
struct TypedModule {
    // `-fnative-numbers` (primitives.md §5): this module's `/`, `//`, `%`, `**` and stdlib `math` calls on Python
    // numbers compute as `cython.double` / `cython.longlong` would. Set by the driver; read by S6.
    bool native_numbers = false;
    std::string dotted_name;
    // The module's top-level statements (pipeline.md S5's "module-top-level
    // statement handling" bullet) -- everything outside any class/function,
    // in source order, kind == Block.
    TypedNode top_level;
    // Free functions and methods, each fully walked (kind == Block bodies).
    std::map<std::string, TypedFunctionBody> functions;
    // Every compound default value written in this module -- a parameter default, a dataclass field default, a
    // `default_factory` lambda's body -- typed against its declared slot exactly like a `return` value
    // (checker.cpp's check_default_value), keyed by the default's own AST node. Codegen emits a default from this
    // typed tree, never from its source text (emit_source.h's render_typed_default_value).
    std::map<const natpy::frontend::AstNode*, TypedDefault> default_values;
};

}  // namespace natpy::ir
