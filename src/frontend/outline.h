// outline.h -- S2: ModuleOutline extraction (see
// docs/04-compiler-internals/pipeline.md "S2 -- Outline extraction").
//
// A single read-only walk of the *top level* of a module's AST (class bodies
// are walked only to the depth of member declarations; function bodies are
// never entered). The result is the ModuleOutline: the syntactic declaration
// surface, with every type reference left unresolved as a small syntactic
// subtree (a "type expression") -- resolving names belongs to S4.
//
// Ownership: a ModuleOutline owns the AstNode it was extracted from (moved
// in at construction). Every `TypeExpr` (a bare `const AstNode*`) and every
// other AstNode pointer stored in the outline (default expressions, base
// lists, ...) points into that owned tree, so a ModuleOutline is safe to
// keep around and hand to later stages without dangling -- as long as it is
// never copied (it isn't copyable: AstNode itself is move-only because its
// children are owned via std::unique_ptr).
#pragma once

#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "ast.h"

namespace natpy::frontend {

// A type expression is a syntactic subtree preserved verbatim from the
// annotation's AST: a bare Name, a dotted Attribute path, a Subscript
// generic (list[T], dict[K, V], Callable[[A], R]), or a `X | None` union
// (which CPython parses as BinOp(op=BitOr) -- there is no dedicated union
// node). nullptr means "no annotation was present" (e.g. `self`/`cls`, or an
// untyped parameter -- a strict-typing error caught later, not here).
using TypeExpr = const AstNode*;

// PEP 695 bracketed type parameter (`class Box[T]:` / `def first[T](...)`),
// one entry per `TypeVar` AST node in a `ClassDef`/`FunctionDef`'s own
// `type_params` list. `bound`/`default_value` are unresolved type
// expressions (nullptr when absent), mirroring every other TypeExpr in this
// file -- S4 (sema/interface.cpp) resolves them against the module's own
// TypeResolver, same as any other annotation (generics.md's "Resolved"
// section: bounded/defaulted type parameters).
struct TypeParamInfo {
    std::string name;
    TypeExpr bound = nullptr;          // TypeVar.bound, e.g. `SomeBase` in `T: SomeBase`
    // A constrained parameter (`T: (float, Vector2F)`, generics.md §6): CPython
    // parses the parenthesized set as `TypeVar.bound = Tuple(elts)`, which
    // extract_type_params splits into one entry per member here, leaving
    // `bound` null -- a parameter is either bounded or constrained, never both.
    std::vector<TypeExpr> constraints;
    TypeExpr default_value = nullptr;  // TypeVar.default_value, e.g. `int` in `T = int`
};

enum class ImportKind { Import, FromImport };

struct ImportedSymbol {
    std::string name;                  // the symbol imported, e.g. "TokenManager"
    std::optional<std::string> alias;  // the `as T` alias, if present
    natpy::diagnostics::SourceSpan span;
};

// One import statement's worth of edges. `import a.b.c` produces one
// ImportDecl per dotted name in `Import.names` (symbols left empty);
// `from a.b.c import S [as T], ...` produces one ImportDecl for the target
// module `a.b.c` carrying one ImportedSymbol per imported name. These
// doubles as S3's import-graph edges (pipeline.md S2's own framing).
struct ImportDecl {
    ImportKind kind = ImportKind::Import;
    std::string module;                        // dotted target module name ("a.b.c")
    int level = 0;                              // relative-import dot count; 0 = absolute
    std::optional<std::string> module_alias;    // `import a.b.c as x`
    std::vector<ImportedSymbol> symbols;        // populated for FromImport only
    // True only for the S2.5 synthesized `from builtins import <name>` edge
    // (driver.cpp) that puts every builtins name in implicit scope. An
    // implicit import never makes its names part of *this* module's own
    // re-exportable surface (modules.md §1a) -- only an import written in
    // the source does.
    bool implicit = false;
    natpy::diagnostics::SourceSpan span;
};

// How a parameter binds at the call site (mirrors `arguments`' five buckets).
// S2 keeps this distinction because it is part of the syntactic signature;
// flattening self/cls and computing C++-facing categories is S4's job.
enum class ParamKind { PositionalOnly, PositionalOrKeyword, VarArg, KeywordOnly, KwArg };

struct Param {
    std::string name;
    ParamKind kind = ParamKind::PositionalOrKeyword;
    TypeExpr type = nullptr;
    // The default *expression*, kept as syntax (not evaluated) -- defaults
    // are part of the interface because they become native C++ default
    // arguments. has_default is redundant with `default_expr != nullptr`
    // for constant defaults, but keeps `default_expr == nullptr` unambiguous
    // for "explicit default of a value we don't preserve" vs "no default".
    bool has_default = false;
    const AstNode* default_expr = nullptr;
    natpy::diagnostics::SourceSpan span;
    // True iff the function's own body (not counting a nested
    // FunctionDef/AsyncFunctionDef/Lambda, which has its own scope) contains a
    // plain `<name> = ...`/augmented-assign/`for <name> in ...` rebind of this
    // exact parameter name anywhere, including nested one or more `if`/`while`/
    // `for`/`try` blocks deep -- detected once here (extract_function_sig) the
    // same way is_generator's yield-detection is, rather than re-walked later.
    // A `const T&` parameter (value-vs-reference.md §4a) is a const C++ binding,
    // but Python parameters are ordinary reassignable locals -- a body that
    // rebinds the name gets a mutable shadow copy of it (emit_source.cpp's
    // emit_reassigned_param_shadow_prologue); the signature does not change.
    bool is_reassigned_in_body = false;
    // True iff the body writes through this parameter in place -- an
    // `Assign`/`AugAssign`/`AnnAssign`/`For`/`Delete` target that is an
    // attribute or subscript chain rooted at the bare name (`p.x = v`,
    // `p.a[0].b += v`) -- or binds the name inside an unpacking target
    // (`p, q = q, p`). Same scope rules as is_reassigned_in_body; same shadow.
    bool is_mutated_in_body = false;
};

// Which property role (if any) a method plays, recognized from its
// decorators: a bare `@property` (Getter) or `@<name>.setter` /
// `@<name>.deleter` whose decorator base matches the method's own name
// (Setter/Deleter). Property methods are renamed to the C++-member spelling
// `__natpy_get_<name>` / `__natpy_set_<name>` / `__natpy_del_<name>` at S2
// (they stay in `methods` so codegen emits them as ordinary C++ members),
// and grouped into `ClassDecl::properties` by their original name (Phase B
// of the @property plan, see plan-properties.md).
enum class PropertyKind { None, Getter, Setter, Deleter };

// One custom-decorator argument at an application site
// (`@trazar(prefijo="PROD")`), kept as syntax exactly like Param::default_expr
// -- S2 does not evaluate it. `name == nullopt` means a positional argument.
// Constant-folding (function-decorators.md §7) is S4/S5's job.
struct DecoratorArg {
    std::optional<std::string> name = std::nullopt;
    const AstNode* value = nullptr;
    natpy::diagnostics::SourceSpan span;
};

// One application of a custom (user-defined) decorator on a function or
// method, in source order -- the outermost decorator first (function-
// decorators.md §9). `name` is the local decorator binding; `module` is set
// for a qualified imported binding. Compiler-recognized decorators are folded
// into FunctionSig's flags instead and never appear here.
struct DecoratorApplication {
    std::string name;
    // Set when the decorator is written as `module_name.decorator`. The
    // defining module is resolved in S4; keeping the syntactic module here
    // lets S4 distinguish a qualified imported decorator from a local name.
    std::optional<std::string> module;
    std::vector<DecoratorArg> args;
    natpy::diagnostics::SourceSpan span;
};

// S2's purely syntactic (pre-type-check) read of an `__init__`'s own leading
// `super().__init__(...)` call, if it has one as its first real statement
// (past a leading docstring). This is the ONE place codegen (emit_source.cpp
// `collect_transitive_vbase_inits`) can get GROUND TRUTH about what a
// cross-module ancestor's constructor forwards to *its own* base, instead of
// guessing from signature shape alone (comparing param name lists) -- the
// guess is unsound whenever a base parameter this class doesn't itself
// declare is simply never mentioned by the call (left at its own default,
// always safe) vs. actually computed and silently dropped (classes-
// inheritance.md). Absent (`nullopt` on FunctionSig::super_init_call) when
// `__init__`'s first statement isn't a `super().__init__(...)` call at all;
// codegen falls back to its existing conservative signature-shape heuristic
// in that case.
struct SuperInitCallShape {
    // True iff the call has zero positional and zero keyword arguments
    // (`super().__init__()`) -- every one of the base's own constructor
    // parameters is then safely left at its own default.
    bool is_bare = false;
    // One entry per argument in the call's own source order (positional
    // first, matching AST convention -- see extract_super_init_call_shape).
    struct Arg {
        // Empty for a positional argument; the keyword name otherwise.
        std::string keyword;
        // The referenced `Name`'s id when this argument is literally a bare
        // `Name` -- almost always one of this `__init__`'s own parameters
        // (checker.cpp/emit_source.cpp resolve/validate that elsewhere; S2
        // does not have param scoping information to confirm it here, only
        // syntax). Empty when the argument is any other expression (a
        // literal, a computed call, `x + 1`, ...) -- not statically
        // forwardable across the module boundary, since S2 cannot see or
        // reproduce that expression's value from a different module.
        std::string name_ref;
    };
    std::vector<Arg> args;
    // Target names of any `(name := value)` walrus assignment nested
    // anywhere inside this call's own argument expressions (e.g. inside a
    // list-literal argument's element), in encounter (source, left-to-right)
    // order -- purely syntactic, no type information needed. Empty for the
    // overwhelmingly common case (no walrus in the call at all). Drives the
    // delegating-constructor lowering in emit_header.cpp/emit_source.cpp for
    // compiler-gap #2 (a walrus assigned inside a super().__init__()
    // argument, read again afterward in the constructor body) -- see
    // emit_source.cpp's emit_constructor for the mechanism.
    std::vector<std::string> walrus_target_names;
};

// What a function's `@__noexcept__` decorator says, if anything: `Default` leaves the decision to
// noexcept inference (noexcept-inference.md), `On` is a trusted assertion, `Off` forbids `noexcept`.
enum class NoexceptSpec : uint8_t { Default, On, Off };

// Shared shape for both methods and free functions.
struct FunctionSig {
    std::string name;
    std::vector<Param> params;
    TypeExpr return_type = nullptr;
    PropertyKind property_kind = PropertyKind::None;  // see PropertyKind above
    bool is_static = false;      // @staticmethod
    bool is_classmethod = false; // @classmethod
    // A classmethod whose body uses `cls` as a class *value* -- `cls(...)`, `cls.m(...)`, `cls` passed, returned
    // or compared -- rather than only reading `cls.attr`. NatPy binds `cls` statically to the declaring class
    // (classes-inheritance.md §5), so such a method gives CPython's answer only when it runs for that very class.
    bool uses_cls_value = false;
    // The members this method reaches through a zero-argument `super().<name>` (classes-inheritance.md §1a):
    // where super() lands depends on the MRO of the instance's class, which S4 checks per subclass.
    std::vector<std::string> super_calls;
    bool is_overload = false;    // @overload
    // An `@overload` stub whose body is more than a docstring and `...`/`pass`: that overload's own body, run
    // instead of the implementation's for the calls bound to it (functions-and-calls.md §11a). Allowed only on an
    // overload whose parameters name a `cython.*` type (interface.cpp's resolve_overload).
    bool has_own_body = false;
    bool is_abstract = false;    // @abstractmethod (used for interface-shape detection)
    bool is_final = false;       // @final (typing.final) -- no subclass may override this method
    bool is_inline = false;      // @__inline__ -- emit C++ `inline` on the out-of-line definition
    // @__noexcept__ / @__noexcept__(True) -> On, @__noexcept__(False) -> Off (noexcept-inference.md).
    NoexceptSpec noexcept_spec = NoexceptSpec::Default;
    bool noexcept_malformed = false;  // an argument other than one literal bool
    // @__opaque_body__ -- leave this generic body unchecked against its own
    // type parameters, deferring to the C++ instantiation (cpp-glue.md).
    bool is_opaque_body = false;
    // `@functools.lru_cache(maxsize=N)` / `@lru_cache` / `@cache` (docs/05-stdlib/modules.md's `functools` row):
    // the function's results are memoized per argument tuple. `lru_cache_maxsize` is the entry count kept (least
    // recently used evicted first), -1 for an unbounded cache. `lru_cache_malformed` is set when an argument is
    // not a literal the compiler can read (an int >= 0 or None for maxsize, a literal False for typed).
    bool is_lru_cached = false;
    int64_t lru_cache_maxsize = 128;
    bool lru_cache_malformed = false;
    // True iff this function's own body (not counting the body of a further
    // -nested `def`/`AsyncFunctionDef`/`lambda`, which would be a generator
    // in its own right, not this function) contains a `yield`/`yield from`
    // anywhere, including inside a nested `if`/`while`/`for`/`try`
    // (control-flow.md §3) -- this is S2's one exception to "never enter a
    // function body" (this header's own top comment): detecting generator-
    // ness needs a real body walk, done once here rather than re-walked by
    // every later stage. Drives S4's `Generator<T>` return-type substitution
    // (interface.cpp's resolve_function) and S6's `co_yield`/`co_return`
    // statement lowering (emit_source.cpp).
    bool is_generator = false;
    // Only meaningful when `name == "__init__"`: see SuperInitCallShape above.
    // Another exception to "never enter a function body" for the same reason
    // as `is_generator` -- a single syntactic read here, reused by every
    // later stage instead of re-walked.
    std::optional<SuperInitCallShape> super_init_call;
    // PEP 695 bracketed type parameters (`def first[T](...)`), each carrying
    // its own optional bound/default (generics.md's "Resolved" section).
    // Empty for an ordinary (non-generic) function. A *method* may also carry
    // its own type params in addition to the enclosing class's (generics.md).
    std::vector<TypeParamInfo> type_params;
    // Custom (user-defined) decorator applications, outermost first (see
    // DecoratorApplication). A function that carries at least one
    // of these is a *decorated target*: its body is moved to a hidden impl
    // function and the public name becomes the wrapper chain
    // (function-decorators.md §5/§9). Empty for an undecorated function and
    // for a decorator-template definition itself.
    std::vector<DecoratorApplication> decorator_apps;
    // The `@overload`-decorated stubs declared for this name immediately
    // before this implementation (typing.overload), in declaration order.
    // Non-empty only on the undecorated implementation; the stubs themselves
    // are never registered as separate methods/functions. S4 resolves each
    // into ResolvedFunction::overloads, S5 checks this implementation's body
    // once per stub and S6 emits one C++ overload per stub
    // (functions-and-calls.md §11).
    std::vector<FunctionSig> overloads;
    natpy::diagnostics::SourceSpan span;
};

struct Field {
    std::string name;
    TypeExpr type = nullptr;
    // True for `x: Final[T]` (final-constants.md). Unlike a local/module
    // `Final` binding, a Final field is enforced purely at the NatPy
    // semantic-checking layer (validate.cpp's check_final_fields_not_
    // violated: write-once, `__init__`-only) and emits no C++ `const` --
    // forcing `const` on a class member would require every constructor
    // that sets it to use a member-initializer list, which a hand-written
    // `__init__` doing `self.x = value` in its body does not, and would
    // ripple into the class's copy/move semantics for little benefit. See
    // ResolvedType::is_final's own comment for the local/module-var case,
    // which *does* emit `const`.
    bool is_final = false;
    // The class-body default expression (`x: int = 0`), kept as syntax --
    // mirrors Param::default_expr/has_default above. Feeds the synthesized
    // dataclass constructor's parameter defaults (S4/S6); a class with an
    // explicit __init__ ignores this entirely.
    bool has_default = false;
    const AstNode* default_expr = nullptr;
    // `x: T = dataclasses.field(...)` (dataclasses.md §6): `field_call` is that call,
    // `default_expr` its `default=` value, and `default_factory` its `default_factory=`
    // callable (run once per construction that omits the field). `compare`/`hash` select the
    // field for the synthesized `__eq__`/ordering and `__hash__`; an unset `hash` follows
    // `compare`, as in CPython.
    const AstNode* field_call = nullptr;
    const AstNode* default_factory = nullptr;
    bool compare = true;
    bool repr = true;
    std::optional<bool> hash;
    natpy::diagnostics::SourceSpan span;
};

// Best-effort interpretation of `@dataclass(...)`. `present` is false when
// the class has no `@dataclass` decorator at all (frozen/eq are then
// meaningless and left at their defaults).
struct DataclassInfo {
    bool present = false;
    bool frozen = false;
    bool eq = true;      // dataclass's own default
    bool order = false;  // dataclass's own default
    bool unsafe_hash = false;  // dataclass's own default
    // `init` -- dataclass's own default is True (synthesize a constructor
    // over the field list). `@dataclass(init=False)` on a `@value_type`
    // class suppresses that mechanical field constructor and instead
    // lowers the class's own `def __init__(self, ...)` into the C++
    // struct's constructor (value-vs-reference.md §2a). Cython could not
    // give a value type an arbitrary CPython-shaped constructor; NatPy can.
    bool init = true;
    bool repr = true;
};

// One entry of `@__cpp_include__(header, undef_capture={...})`'s
// `undef_capture` dict (docs/04-compiler-internals/cpp-glue.md): `symbol`
// is a dict key (the macro name to rescue before it leaks into the rest
// of this module's generated header, and beyond it into every other
// module sharing the unified stdlib PCH -- `errno` from `<cerrno>` is the
// motivating case, an object-like macro that silently rewrites any field/
// parameter/local anywhere in the whole program literally spelled
// `errno`). `cpp_type` is the dict value: `"int"`/`"float"`/`"bool"` (a
// bare `Name` naming one of NatPy's three numeric-primitive types) emits
// a tiny inline accessor function capturing the macro's *live* expansion
// (not a frozen constant -- see the codegen site's own comment for why
// that distinction matters for a stateful macro like `errno`) before
// `#undef`-ing it; `std::nullopt` (the dict value was a bare `None`)
// means "just undef this symbol, no accessor needed" (a macro whose only
// job was to collide, never to be read back).
struct CppIncludeCapture {
    std::string symbol;
    std::optional<std::string> cpp_type;
};

// One `@__cpp_include__(...)` decorator occurrence. A class may carry
// several (stacked decorators, one per header) -- ClassDecl::cpp_includes
// holds one entry per occurrence, in decorator-list order.
//
// Every captured symbol is genuinely undefined for the *whole* module,
// not just this one decorator's declaring class -- codegen (emit_header
// .cpp) collects every capture across all of a module's classes, emits
// every accessor first (while every macro is still live), then wraps the
// rest of the header's declarations in one shared `#pragma
// push_macro("SYMBOL")` / `#undef SYMBOL` ... `#pragma pop_macro
// ("SYMBOL")` bracket -- so any subsequent declaration in this module
// (an `extern` variable, a field, a parameter) can freely reuse the bare
// name (the actual point of the feature: `builtins.py`'s `OSError` once
// collided with a field literally named `errno` before `undef_capture`
// existed). The bracket is scoped to just this header (reversible via
// `pop_macro`) because a header, unlike a `.cpp`, can be `#include`d
// from many different contexts and must leave the preprocessor state as
// it found it; the module's own `.cpp` (which `#include`s this header
// first) re-`#undef`s the same symbols on its own, unscoped, right
// before its own body -- see emit_source.cpp's `render()`.
struct CppIncludeSpec {
    std::string header;
    std::vector<CppIncludeCapture> undef_capture;
    // `cpp_only`: this header is included only in the module's generated
    // `.cpp`, never in its `.h` -- defaults to `True` (favoring the common
    // case, so a header's transitive consumers aren't forced to pull in a
    // heavy/leaky external header they don't need) and must be explicitly
    // set to `False` when a header-visible declaration -- a class-body
    // raw field/base, or any other symbol that renders directly into the
    // generated `.h` -- genuinely needs the header present there too. The
    // class author is responsible for making that call correctly: naming
    // a symbol from a `cpp_only` header anywhere that renders into the
    // header itself is a backend compile error, not something S2-S5 can
    // catch.
    bool cpp_only = true;
};

// A PEP 695 `type X = <value>` type alias, optionally generic with bracketed
// type parameters (`type Pair[T] = tuple[T, T]`). See type-aliases.md and
// generics.md. Also used for a class-body alias (`class C: type AP = ...`,
// see ClassDecl::type_aliases below) -- moved ahead of ClassDecl so the
// latter can hold a `std::vector<TypeAliasInfo>` member.
struct TypeAliasInfo {
    std::string name;
    TypeExpr value = nullptr;            // the RHS expression
    std::vector<TypeParamInfo> type_params;  // non-empty for generic aliases
    natpy::diagnostics::SourceSpan span;
};

struct ClassDecl {
    std::string name;
    std::vector<TypeExpr> bases;  // unresolved type expressions, in `bases` order
    bool is_value_type = false;   // @value_type present
    bool is_final = false;        // @final (typing.final) -- no subclass may inherit this class
    bool enum_unique = false;     // @enum.unique -- no member may repeat an earlier member's value
    // @__cpp_include__("header.h"[, undef_capture={...}]) -- a compiler-
    // primitive class decorator that causes the generated header for this
    // class to emit `#include "header.h"` (or `#include <header.h>` if the
    // string is spelled with angle brackets), so a class body can bridge
    // into a hand-written C++ base/type via __emit_cpp__ (docs/04-
    // compiler-internals/cpp-glue.md). A class may stack several of these
    // (one per header); empty means no decorator was present at all.
    std::vector<CppIncludeSpec> cpp_includes;
    // @__instantiate__("args", ...) -- each string is one raw C++ template-argument list this generic class is
    // explicitly instantiated with in its module's `.cpp`, and declared `extern template` for in its header
    // (cpp-glue.md). `instantiate_malformed` when an argument is not a string literal.
    std::vector<std::string> instantiations;
    bool instantiate_malformed = false;
    DataclassInfo dataclass;
    // Best-effort: true when the class body declares no fields and every
    // method is an @abstractmethod stub (S4 does the real validation against
    // classes-inheritance.md's interface rules; this is only a hint).
    bool is_interface_shape = false;
    std::vector<Field> fields;      // in declaration order (layout-relevant for value types)
    std::vector<FunctionSig> methods;
    // One entry per distinct property name found among the class's methods
    // (see PropertyKind): `getter_method`/`setter_method`/`deleter_method`
    // are indexes into `methods` (the renamed `__natpy_get_*` /
    // `__natpy_set_*` / `__natpy_del_*` signatures). Phase B (S2) populates
    // this; S4 resolves it into per-property value types and S6 emits the
    // synthesized descriptor classes (plan-properties.md).
    struct PropertyDecl {
        std::string name;
        std::optional<size_t> getter_method;
        std::optional<size_t> setter_method;
        std::optional<size_t> deleter_method;
    };
    std::vector<PropertyDecl> properties;
    // `enum.Enum`/`IntEnum`/`StrEnum` members: a plain `NAME = <constant>`
    // assignment directly in the class body, in declaration order
    // (value-vs-reference.md §7). Captured unconditionally for any class
    // whose body contains such assignments -- S2 does not resolve `bases`,
    // so it cannot yet tell whether this class is actually an enum; S4
    // decides relevance via the class's resolved base list. `value` is null
    // when the RHS isn't a `Constant` node (S4 rejects those with a
    // diagnostic rather than silently dropping them).
    struct EnumMember {
        std::string name;
        const AstNode* value = nullptr;
        natpy::diagnostics::SourceSpan span;
    };
    std::vector<EnumMember> enum_members;
    // Class-body PEP-695 `type X = <value>` aliases (type-aliases.md), in
    // declaration order -- e.g. `class GridBase: type AP = _GridBaseAP`.
    // Unlike a module-level TypeAliasInfo (ModuleOutline::type_aliases,
    // resolved eagerly into TypeResolver's own_type_aliases_by_name_ table
    // for use in type-annotation position), a class-body alias is also read
    // as a plain VALUE off the class (`cls.AP` inside a @classmethod,
    // `GridBase.AP` externally) -- interface.cpp's resolve_class resolves
    // each entry into ClassInterface::type_aliases, and checker.cpp's
    // type_of_attribute/emit_source.cpp's emit_attribute give `cls.AP`/
    // `GridBase.AP` the exact same `type[C]` value shape a bare class name
    // already has, so the existing enum-member/class-constant/property
    // machinery for a `type[C]`-typed receiver picks the read up unchanged.
    std::vector<TypeAliasInfo> type_aliases;
    // Class-body-level `__emit_cpp__("raw C++ text")` statements (docs/04-
    // compiler-internals/cpp-glue.md's "class-body-level __emit_cpp__"
    // section) -- a bare `__emit_cpp__(...)` call appearing directly in the
    // class body (not inside a method). Zero or more, in source order.
    // Spliced verbatim into the generated class body immediately after the
    // opening `public:` label and before any NatPy-declared fields (S6,
    // emit_header.cpp's emit_ref_class/emit_value_type_class) -- this is
    // what lets a stdlib class (e.g. `list[T]`) declare a raw storage field
    // (with its own access-specifier label, e.g. `protected:`) and a raw
    // constructor without the compiler needing to understand either. A
    // malformed call shape here (not exactly one string-literal positional
    // argument) is simply not captured -- S2 stays best-effort/lax by
    // design (see this header's top comment); there is no S5 re-check of
    // class-body statements the way there is for `__emit_cpp__` inside a
    // function/method body (checker.cpp's check_stmt), since class bodies
    // are never walked as a generic statement list.
    std::vector<std::string> emit_cpp;
    // PEP 695 bracketed type parameters (`class Box[T]:`) -- see
    // FunctionSig::type_params's comment. Non-empty here means the whole
    // class (fields, bases, every method's parameter/return annotations) is
    // monomorphized as a C++ class template (generics.md §2/§4).
    std::vector<TypeParamInfo> type_params;
    natpy::diagnostics::SourceSpan span;
};

// A compile-time int/bool scalar: the only value kind a conditional-import
// condition computes with (modules.md §9). Python's `True == 1` holds, so
// `is_bool` only affects how the value is rendered.
struct LiteralConst {
    int64_t value = 0;
    bool is_bool = false;
};

struct ModuleVar {
    std::string name;
    TypeExpr type = nullptr;
    // The initializer, when written -- what a bare `Final` annotation's type is inferred from (S4).
    const AstNode* value = nullptr;
    // Set for `Final` / `Final[int]` / `Final[bool]` with a direct int/bool literal initializer:
    // what another module's conditional-import condition may read (modules.md §9).
    std::optional<LiteralConst> literal_final_value;
    natpy::diagnostics::SourceSpan span;
};

// A module-level *candidate* custom-decorator definition (function-decorators
// .md §3). S2 records it syntactically -- S4/S5 own the real shape validation
// (which then derives the wrapper template, the hidden metadata parameters,
// and the adapter contract from `def`'s body). `def` points into
// ModuleOutline::ast.
struct DecoratorTemplate {
    std::string name;
    const AstNode* def = nullptr;
    natpy::diagnostics::SourceSpan span;
};

// The per-module declaration surface extracted by S2. Owns the AstNode it
// was built from (see the header comment above) -- move-only.
struct ModuleOutline {
    explicit ModuleOutline(AstNode module_ast) : ast(std::move(module_ast)) {}

    ModuleOutline(const ModuleOutline&) = delete;
    ModuleOutline& operator=(const ModuleOutline&) = delete;
    ModuleOutline(ModuleOutline&&) = default;
    ModuleOutline& operator=(ModuleOutline&&) = default;

    std::string dotted_name;
    AstNode ast;  // owns the tree every TypeExpr/AstNode* below points into

    std::vector<ImportDecl> imports;
    // `from natpy import <name> [as <alias>]` bindings for the five cpp-glue
    // primitives (`value_type`, `__cpp_include__`, `__emit_cpp__`,
    // `__inline__`, `__noexcept__` -- docs/04-compiler-internals/
    // cpp-glue.md). `natpy` carries no compiled content (see
    // is_recognized_external_module), so these never become a real
    // ImportDecl/graph edge; this map exists purely so S2's own
    // decorator/emit_cpp recognition (below) and S6's body-checker
    // (sema/checker.cpp) can enforce "mandatory import before use" --
    // keyed by the *local* bound name (post-`as`-alias) -> canonical
    // primitive name actually imported.
    std::map<std::string, std::string> natpy_symbol_imports;
    // `import natpy` / `import natpy as X` -- the local bound module name,
    // if this file imported the module itself (enables
    // `natpy.__emit_cpp__(...)` module-qualified usage); nullopt if never
    // imported.
    std::optional<std::string> natpy_module_import;
    std::vector<ClassDecl> classes;
    std::vector<FunctionSig> functions;
    std::vector<ModuleVar> variables;
    // Module-level `__cpp_include__("header.h", ...)` statements, in source
    // order (cpp-glue.md): the same contract as a class's
    // `@__cpp_include__`, without a class to hang it on. Emitted ahead of
    // every class's own includes.
    std::vector<CppIncludeSpec> cpp_includes;
    std::vector<TypeAliasInfo> type_aliases;
    // Candidate custom-decorator definitions (function-decorators.md §3),
    // in source order. A name in here is what a FunctionSig's
    // `decorator_apps` may legally reference.
    std::vector<DecoratorTemplate> decorators;

    // FP_out(m): a deterministic hash over a canonical (formatting/comment/
    // body-content independent) rendering of the above -- see
    // canonical_outline_string() in outline.cpp. Not persisted/cached yet
    // (no cache store exists); recomputed on every run.
    uint64_t fp_out = 0;
};

// Extracts the ModuleOutline for `dotted_name` from `module_ast` (the root
// Module node returned by parse_module). Takes ownership of `module_ast`
// (moved into the returned ModuleOutline).
//
// This is a read-only walk of the module's top level only; malformed input
// that doesn't fit S2's assumptions (e.g. a decorator shape it doesn't
// recognize) degrades gracefully -- best-effort fields are left at their
// defaults -- rather than crashing. Genuinely inconsistent input (should not
// happen for anything parse_module accepted) reports a Stage::Outline
// diagnostic instead of throwing.
ModuleOutline extract_outline(AstNode module_ast, const std::string& dotted_name,
                              natpy::diagnostics::DiagnosticSink& diagnostics);

// Whether `stmt` is a module-level `__cpp_include__(...)` statement (an
// `Expr` wrapping a call to the bare name `__cpp_include__`). S2 records it
// in ModuleOutline::cpp_includes; S5 skips it like a docstring.
bool is_module_cpp_include_stmt(const AstNode& stmt);

// Appends the ImportDecl(s) of one top-level `Import`/`ImportFrom` statement to `outline.imports`,
// exactly as S2 does for an unconditional import. S2.6 uses it for a selected conditional-import arm.
void extract_import_statement(const AstNode& stmt, ModuleOutline& outline,
                              natpy::diagnostics::DiagnosticSink& diagnostics);

// Whether an `@overload` stub's body is more than its signature's placeholder: anything besides string constants
// (a docstring; `...` reaches here as the string "Ellipsis") and `pass` -- that overload's own body
// (FunctionSig::has_own_body, functions-and-calls.md §11a).
bool overload_stub_has_own_body(const AstNode& func_def);

// FP_out over the outline's current state; S2.6 recomputes it once a module's conditional imports
// are selected, so the fingerprint reflects the imports actually taken.
uint64_t compute_outline_fingerprint(const ModuleOutline& outline);

}  // namespace natpy::frontend
