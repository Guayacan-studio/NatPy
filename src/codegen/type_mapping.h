// type_mapping.h -- shared Python-type -> C++-type-spelling helpers used by
// both emit_header.cpp (S6a) and emit_source.cpp (S6b), so the two stages
// agree on exactly the same spellings (mapping-tables.md §1-§2).
//
// Two independent code paths exist here, and both are needed:
//   - cpp_storage_type / cpp_param_type: map an already-resolved
//     sema::ResolvedType (what ResolvedField/ResolvedParam/ResolvedFunction
//     carry) to a C++ type string. Correct for every *top-level* type, but
//     a generic container's element type is stored as a bare TypeId (see
//     sema/types.h's own header comment: TypeId::args is
//     std::vector<TypeId>, not std::vector<ResolvedType>) -- so nested
//     nullability (`list[A | None]`) is not representable through this path
//     alone.
//   - render_type_annotation: walks the *raw annotation AST* directly
//     (Name / Attribute / Subscript / `X | None` BinOp -- the same shapes
//     frontend::TypeExpr covers) and therefore *can* recover nested
//     nullability, because it never round-trips through TypeId. S6b uses
//     this for local variable declarations, where the annotation AST is
//     always reachable via TypedNode::ast (an AnnAssign's "annotation"
//     field, or a parameterized constructor call's Subscript callee, e.g.
//     `list[A | None]()`).
// Header emission (S6a) only ever needs the first path: no fixture in this
// battery declares a field or parameter of a nested-nullable-generic type,
// so the ResolvedType-based mapping's blind spot never triggers there.
#pragma once

#include <map>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include "../frontend/ast.h"
#include "../frontend/outline.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"
#include "../sema/types.h"

namespace natpy::codegen {

// The (`__name__`, `__module__`) a class value reports: its own, except for the stdlib's `_`-prefixed `builtins`
// classes re-exported under a public name (collections/abc.py, os, typing) and the views of `tuple` and `range`.
std::pair<std::string, std::string> class_public_name(const std::string& module, const std::string& name);

// The single choke point for turning a Python-visible identifier into the
// C++ token it is emitted as. Two categories of "well-known reserved
// identifier" get a deterministic `_npy7` suffix; every other name is
// returned verbatim:
//
//   1. a reserved C++ keyword (`default`, `template`, `union`, `new`, ...)
//      -- an ordinary Python identifier, not a Python keyword, so source
//      using it as a parameter/variable/field/method name type-checks fine
//      but cannot be emitted as a C++ identifier verbatim;
//   2. a curated set of object-like C/C++ standard-library macros
//      (`stdin`/`stdout`/`stderr`, `errno`, `SEEK_SET`/`SEEK_CUR`/
//      `SEEK_END`, `EOF`, `NULL`, ...) that a header globally reachable in
//      every generated translation unit `#define`s. The preprocessor
//      rewrites such a name mid-token regardless of `namespace`/scope, so
//      a namespace-scope declaration `NatPy::io::SEEK_SET` is just as
//      broken as a bare one -- the `_npy7` spelling sidesteps it entirely.
//
// The Python-visible name is unchanged: this is purely the emitted C++
// spelling, applied symmetrically at the declaration site and at every
// reference (module variable, class field, method, parameter, local).
// Idempotent (`foo_npy7` is neither a keyword nor a reserved macro) and a
// no-op on NatPy-internal names (`__main__`, `self`, `cls`, dunders --
// none of which are in either set), so it is safe to route every emission
// site through it unconditionally.
std::string cpp_safe_identifier(const std::string& name);

// "a.b.c" -> "a/b/c" (module_map.h's own convention, mirrored here so
// codegen doesn't need to depend on discovery/module_map.h).
std::string module_path_slashes(const std::string& dotted_name);

// A root-level module (no '.' in its dotted name, e.g. "string", "main") is
// emitted as "<name>/__init__.h" / "<name>/__init__.cpp" -- wrapped in its
// own directory -- rather than a bare "<name>.h" sitting directly in
// out_dir. A nested module ("a.b.c") stays a plain leaf file at
// "a/b/c.h" / "a/b/c.cpp", unchanged. This asymmetry exists specifically to
// keep every *root*-level name (which is where NatPy's own stdlib module
// names live -- "string", "math", "types", "abc", ... -- names that
// deliberately collide with real C standard headers) out of any directory
// that could ever legitimately appear on an angle-bracket search path: since
// "string.h" does not exist as a literal filename anywhere under out_dir,
// out_dir itself (and a library bundle's include/ dir) can safely go on
// plain `/I`/`-I` for cross-module resolution -- including on MSVC, whose
// `/I` has no quote-only mode and would otherwise let it shadow the real
// <string.h> for the STL's own angle-bracket includes (see driver.cpp's
// req.include_dirs construction and cxx_invoke.cpp's build_msvc_argv).
// Nested modules have no such collision risk (arbitrary user-chosen dotted
// names), so they don't need the wrapping.
std::string module_header_relpath(const std::string& dotted_name);
std::string module_source_relpath(const std::string& dotted_name);

// The include text a module's own generated .cpp uses for its own header:
// the basename of module_header_relpath() -- "__init__.h" for a root
// module, or "<leaf>.h" for a nested one. Always resolves via plain
// same-directory quote-include search on every compiler, since a module's
// .cpp/.h are always emitted into the same directory as each other.
std::string module_own_header_include(const std::string& dotted_name);

// "a.b.c" -> "NatPy::a::b::c"
std::string module_namespace(const std::string& dotted_name);

// ---------------------------------------------------------------------- //
// #line directive support (cli.md's `--no-line-directives`) -- shared by
// emit_source.cpp (S6b, its main use) and emit_header.cpp (S6a), which needs
// the same reset mechanism for the typed bodies it splices in for generic
// classes/functions (generics.md §4, emit_source.h's render_generic_definition).
// ---------------------------------------------------------------------- //

// Backslash-escapes `\` and `"` for a path spelled inside a `#line N "..."`
// directive's string literal -- matters for Windows paths (`C:\foo\bar.py`).
std::string escape_line_directive_path(const std::string& path);

// Placed at the end of a whole function/method/constructor/property-accessor
// body's rendered text (never after a nested if/for/while/try block, which
// stays inside the same body and is followed by the next Python statement's
// own #line directive). A later call to resolve_line_directive_resets
// rewrites every occurrence into a real `#line <n> "<generated_filename>"`
// directive once the position within the fully-assembled output is known --
// emitting the reset directly at render time isn't possible, since the text
// is still sitting in a per-function buffer, concatenated into the final
// file (with unknown preceding line count) only later.
extern const char* const kLineDirectiveResetSentinel;

// Second pass over fully-assembled generated text: replaces every reset
// sentinel with a real `#line <n> "<generated_filename>"` directive naming
// the line immediately following it, so debugger/backtrace attribution
// returns to the generated file for the boilerplate between one spliced
// Python-attributed body and the next.
std::string resolve_line_directive_resets(const std::string& content, const std::string& generated_filename);

// Opening/closing brace text for `namespace NatPy::<dotted> { ... }`
// (one nested `namespace X {` per dotted segment, per modules.md §1's
// worked example -- easier to compare-and-swap diff than the C++17
// `namespace a::b::c {` single-line form, and matches the doc's own
// skeleton rendering).
std::string namespace_open(const std::string& dotted_name);
std::string namespace_close(const std::string& dotted_name);

// Fully-qualified C++ spelling for a class TypeId: bare `Name` if
// `id.module == current_module` (or empty/builtin), else
// `NatPy::a::b::c::Name`. The compiler always uses the fully-qualified form
// at use sites rather than tracking which `from ... import` alias (if any)
// is in scope -- always correct, and sidesteps threading alias tables
// through TypedNode (modules.md §1 explicitly allows referencing a symbol
// by its fully-qualified name; only the *emitted* `using` aliases in the
// header are alias-shaped, to satisfy "never emit `using namespace`").
struct AnnotationContext;  // forward-declared here, defined fully below
struct HeaderDepsPlan;     // header_deps.h

std::string qualified_class_name(const natpy::sema::TypeId& id, const std::string& current_module);
std::string qualified_class_name(const natpy::sema::TypeId& id, const std::string& current_module,
                                 const AnnotationContext* ctx);

// Resolves a bare class name (e.g. "list") through `ctx`'s own-module
// symbol table (exactly like resolve_class_name, file-local to
// type_mapping.cpp, which this wraps) and returns its fully-qualified C++
// spelling with no generic-argument suffix (e.g. "list" if `ctx`'s own
// module owns it, "NatPy::builtins::list" otherwise). Used by emit_source.cpp
// call sites that need to construct a real, resolved stdlib class by name
// (e.g. `list[T]`'s literal/comprehension/constructor-call codegen) without
// hardcoding a raw runtime-library template name. Returns `name` itself,
// unqualified, if it cannot be resolved (best-effort fallback, mirrors this
// file's other "unknown name" fallbacks).
std::string qualified_generic_class_name(const std::string& name, const AnnotationContext& ctx);

// Maps a resolved type to its C++ *storage* spelling -- fields, locals,
// return types (mapping-tables.md §1). Nested container args are recovered
// from the TypeId alone (nullability lost for a nested `X | None` -- see
// header comment). A nested arg carries no category of its own, so whether
// `Vec` in `tuple[Vec, Vec]` is a `@value_type` (bare) or a class (`Ref<Vec>`)
// is looked up through `ctx`; there is deliberately no context-free overload.
std::string cpp_storage_type(const natpy::sema::ResolvedType& type, const std::string& current_module,
                             const AnnotationContext* ctx);

// Renders `<Arg0Cpp, Arg1Cpp, ...>` for a generic TypeId's concrete args,
// each spelled via cpp_storage_type (e.g. `Box<int>`'s id.args `[int]` ->
// `<int64_t>`); empty string when `id.args` is empty. Used to instantiate a
// generic class's synthesized descriptor/type accessor at a concretely-typed
// use site (`A[int].age` / `type(a)`) so the emitted call matches how the
// generic class `A<int64_t>` itself renders -- see emit_source.cpp's
// class-attribute-descriptor and `type(x)` paths.
std::string render_generic_args(const natpy::sema::TypeId& id, const std::string& current_module,
                                const AnnotationContext* ctx = nullptr);

// Bare (unwrapped) C++ spelling for a Reference/Interface-category resolved
// type -- the same thing cpp_storage_type would put inside `Ref<...>` /
// `NullableRef<...>`, but without the wrapper. Used at `*args`/`**kwargs`
// call sites (functions-and-calls.md §8) to spell the `list[T]` /
// `dict[str, V]` (i.e. `dict[Ref<builtins::str>, V]`) construction the
// excess arguments are collected into -- `cpp_param_type` would give
// `Ref<list[T]>`, one layer too many for `natpy_make_ref<list[T]>(...)`.
std::string bare_reference_inner_type(const natpy::sema::ResolvedType& type, const std::string& current_module,
                                      const AnnotationContext* ctx);

// Maps a resolved type to its C++ *parameter-passing* spelling
// (mapping-tables.md §2 / value-vs-reference.md §4): routes through
// ResolvedType::passing() to choose ByValue / Ref / NullableRef / ConstRef /
// OptionalValue.
std::string cpp_param_type(const natpy::sema::ResolvedType& type, const std::string& current_module,
                           const AnnotationContext* ctx);

// The spelling of an aggregate parameter (a fixed tuple or @value_type, value-vs-reference.md §4a) whose
// `passing` S4 decided and which differs from cpp_param_type's: `const std::tuple<...>&` for a ConstRef
// tuple, the plain struct for a ByValue @value_type (a generator's, or an override of a base's `T` slot).
// nullopt everywhere else -- cpp_param_type then spells it. A declaration spells a parameter from its ResolvedParam::passing (param_signature_cpp_type).
std::optional<std::string> cpp_aggregate_param_type(const natpy::sema::ResolvedType& type,
                                                    natpy::sema::ParamPassing passing,
                                                    const std::string& current_module, const AnnotationContext* ctx);
// A parameter of `type` spelled by value-vs-reference.md §4a's rule from the type alone, for a slot that has
// no ResolvedParam of its own (a base vtable slot a widening forwarder re-declares).
std::string cpp_param_type_by_rule(const natpy::sema::ResolvedType& type, const std::string& current_module,
                                   const AnnotationContext& ctx);

// Everything render_type_annotation needs to classify a bare class Name (own
// module or cross-module) into (defining module, is_value_type). Unlike S4/
// S5, S6 has the *entire* build's resolved interfaces available (driver.cpp
// threads the whole map through), not just this module's own imports.
struct AnnotationContext {
    const natpy::frontend::ModuleOutline* outline = nullptr;
    const natpy::sema::ResolvedInterface* own_interface = nullptr;
    const std::map<std::string, natpy::sema::ResolvedInterface>* all_interfaces = nullptr;
    // Names of the type parameters (generics.md §4, e.g. `T` in `class
    // Box[T]`/`def first[T](...)`) currently in scope, when this
    // AnnotationContext is used to render a raw annotation AST *inside* a
    // generic class's/function's own body. render_type_annotation's Name
    // case (bare_type_of, type_mapping.cpp) consults this set before falling
    // through to its ordinary class-name resolution, so an opaque `T` used
    // in a local-variable annotation (`previous: T = ...`) or a nested
    // container annotation (`out: list[T] = []`) renders bare -- exactly the
    // same "never Ref<T>/optional<T>-wrapped" treatment cpp_storage_type's
    // ResolvedType::is_type_param path already gives a param/return/field
    // position. Empty (the default) everywhere outside a generic body, so
    // this is a strict no-op addition for every non-generic annotation.
    std::set<std::string> active_type_params;
    // The .cpp emitter's local alias table (module::name -> local `using`
    // alias, e.g. "builtins::str" -> "str"). When non-null, the type-mapping
    // qualified-name paths (qualified_class_name, qualified_generic_class_name,
    // bare_type_of) substitute the local alias instead of spelling a
    // fully-qualified `NatPy::...::Name`, matching the `using` declarations
    // the .cpp emitter places before the bodies. Always null in the header
    // emitter (emit_header.cpp), which must keep every cross-module reference
    // fully-qualified -- so this is a strict no-op for header emission.
    const std::map<std::string, std::string>* import_aliases = nullptr;
    // When non-null (alongside import_aliases), every alias the type-mapping
    // qualified-name paths actually substitute is recorded here (by local
    // name). The .cpp emitter uses this to populate its needed-alias set from
    // the bodies it renders -- necessary because some types are synthesized
    // during codegen (e.g. the upcast cast-target for a `sorted()` call) and
    // never appear in the source AST, so they can't be discovered by a
    // pre-pass walk.
    std::set<std::string>* used_import_aliases = nullptr;
    // Whether S6b (emit_source.cpp) should emit `#line <n> "<file>.py"`
    // directives ahead of each statement it renders (cli.md's
    // `--no-line-directives`). Read only by SourceEmitter; unused by the
    // header emitter's own type-annotation rendering. Default true so every
    // pre-existing 3-argument aggregate-init call site (`{&outline, &own,
    // &all}`) keeps emitting directives unless it explicitly opts out.
    bool emit_line_directives = true;
    // Trailing member on purpose: this struct is aggregate-initialized
    // positionally at several call sites, so a new field can only go last.
    // The enum kind each *enum-kind-bounded* member of `active_type_params` is
    // bounded by (value-vs-reference.md §7): the implicit type parameter a bare
    // `Enum`/`IntEnum`/`StrEnum` parameter annotation desugars to. Emission
    // needs the kind, not just the name -- `isinstance(v, int)` inside such a
    // body is decided from it, and it is the only way to tell a flat enum
    // family apart from an ordinary opaque `T`. Absent for every other type
    // parameter.
    std::map<std::string, natpy::sema::EnumKind> active_type_param_enum_bounds;
    // This module's typed IR: the source of every compound default value (emit_header.cpp's
    // render_default_value_expr). Null where no typed IR exists.
    const natpy::ir::TypedModule* typed = nullptr;
    // Header text emitted after the module-level variable declarations (emit_header.cpp): a generic class's
    // out-of-line member definitions whose bodies name module variables, which a template body defined inside the
    // class -- ahead of those declarations -- could not find. Null outside emit_header.
    std::ostringstream* deferred_header_definitions = nullptr;
    // The library's export macro and a space (`NATPY_API_<lib> `, library_api_macro), written ahead of every header
    // declaration whose definition lands in the module's own .cpp; empty when the build names no library
    // (shared-libraries.md I2/I3). Header-only definitions never get it.
    std::string export_api;
    // The module's header-dependency plan (header_deps.h), set by emit_header: names the classes whose constructor
    // and destructor are declared in the header and defined in the .cpp. Null outside emit_header.
    HeaderDepsPlan* header_deps = nullptr;
};

// `library_name` reduced to a C identifier, every other character replaced with `_`: the `<lib>` of NATPY_API_<lib>,
// NATPY_BUILDING_<lib>, NATPY_SHARED_<lib>, natpy_<lib>_init and the library's file names.
std::string library_identifier(const std::string& library_name);

// `NATPY_API_<lib>`: the macro a library's headers mark their out-of-line declarations with. Each module header
// defines it (library_api_prologue) unless an earlier one did.
std::string library_api_macro(const std::string& library_name);

// The definition of library_api_macro(library_name): it exports when the library itself is being built as a shared
// library (`NATPY_BUILDING_<lib>`), imports when a consumer links it shared (`NATPY_SHARED_<lib>`), and is empty under
// static linkage, so one header serves every linkage (shared-libraries.md I7).
std::string library_api_prologue(const std::string& library_name);

// See header comment: walks a raw type-annotation AST directly to a C++
// type string, preserving nested generic-argument nullability. `as_param`
// selects parameter-passing spelling (ConstRef for non-nullable value
// types) vs. storage spelling (bare value) at the *top* level only --
// nested generic args are always storage-spelled (a list element is never
// itself a "parameter").
std::string render_type_annotation(const natpy::frontend::AstNode* annotation, const AnnotationContext& ctx,
                                    bool as_param = false);

// Returns the *inner* constructible type name for `annotation` -- the same
// classification render_type_annotation uses, but with the Ref<...>/
// NullableRef<...>/std::optional<...> wrapper stripped (a `X | None` union
// is unwrapped to X first). Used at a construction site whose declared
// target type is already known, e.g. `x: list[A | None] = list()` renders
// the RHS as `natpy_make_ref<ListCollection<NullableRef<A>>>()` -- this is the
// `ListCollection<NullableRef<A>>` part; `x: Point = Point(1, 2)` (a
// `@value_type`) needs just `Point` (bare, no `Ref<...>` wrapper) to build
// `Point(1, 2)` rather than `natpy_make_ref<Point>(...)`. Best-effort "object" for
// an unresolvable shape.
std::string cpp_constructible_type(const natpy::frontend::AstNode* annotation, const AnnotationContext& ctx);

// True iff `annotation`'s top-level classification is a @value_type class or
// primitive (i.e. cpp_constructible_type's result is constructed directly,
// `T(...)`, rather than through `natpy_make_ref<T>(...)`).
bool is_value_type_annotation(const natpy::frontend::AstNode* annotation, const AnnotationContext& ctx);

// For emit_source.cpp's list/dict/set-literal codegen (literal_element_type
// and display_slot_types): resolves `annotation` through the FULL alias chain
// -- own-module `type` alias chain-walking AND cross-module alias
// substitution (type-aliases.md) -- and, if what it ultimately names is a
// `base_name`-shaped container ("list"/"set"/"frozenset"/"dict") with
// exactly `n_args` generic arguments, returns each argument's C++ storage
// spelling in declaration order (1 element for list/set/frozenset, 2
// [key, value] for dict). Returns nullopt when the alias-resolved annotation
// isn't `base_name`-shaped with that many args (including when `annotation`
// itself is null, or isn't an alias at all but also isn't already a direct
// `base_name[...]` Subscript) -- callers keep their existing fallback
// (first-element-type inference, then Ref<object>) unchanged in that case.
// This is the one place literal-element-type inference needs to route
// through alias resolution: unlike an ordinary field/param/return position,
// a container *literal*'s expected annotation is looked at directly by
// codegen (raw AST) rather than via an already-resolved ResolvedType, so it
// otherwise never sees through a `type IntList = list[int]`-style alias.
std::optional<std::vector<std::string>> resolve_aliased_container_args(const natpy::frontend::AstNode* annotation,
                                                                          const std::string& base_name,
                                                                          size_t n_args,
                                                                          const AnnotationContext& ctx);

// Looks up a class's ClassInterface anywhere in the build: `ctx.own_interface`
// if `id.module` names the emitting module, else `ctx.all_interfaces`.
// Returns nullptr if not found (best-effort callers degrade gracefully).
const natpy::sema::ClassInterface* find_class_interface(const natpy::sema::TypeId& id, const AnnotationContext& ctx);

// Whether a base of `ci` holds the field `name`: `ci` declaring it again gives it a new starting value, never a second
// storage (classes-inheritance.md §4c).
bool base_holds_field(const natpy::sema::ClassInterface& ci, const std::string& name, const AnnotationContext& ctx);

// Whether `ci`'s `type_npy7` is the runtime's `generic_type` (sema's class_descriptor_is_erased).
bool descriptor_is_erased(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx);

// A nested generic-argument TypeId (reached only through TypeId::args, never
// through an annotation AST) classified into a full ResolvedType: its category
// from the class it names, its nullability from the TypeId itself.
natpy::sema::ResolvedType classify_nested_type_id(const natpy::sema::TypeId& id, const AnnotationContext& ctx);

// True iff `id` names natpy_stdlib/builtins.py's own `Iterator[T]` class, or
// any class that (recursively) inherits it -- see type_mapping.cpp's fuller
// doc comment. Used by emit_source.cpp's general for-loop lowering to skip
// a redundant `.__iter__()` call when the iterated expression is already an
// `Iterator[T]`.
bool is_builtin_iterator_type(const natpy::sema::TypeId& id, const AnnotationContext& ctx);

// True iff `id` names natpy_stdlib/builtins.py's own `list[T]` class (final, so no subclass exists).
bool is_builtin_list_type(const natpy::sema::TypeId& id);

// True iff `ci` transitively derives from one of the runtime's exception classes (exceptions.md §5): walks `ci.bases`
// up through `find_class_interface` until it hits a builtin exception TypeId (module empty) or runs out of resolvable
// bases. emit_header.cpp gives such a class the builtin exceptions' `*args` constructor when it inherits theirs.
bool is_exception_derived_class(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx);
// True when `ci`'s constructor is a builtin exception's own (Python `*args`) one:
// no `__init__` anywhere between `ci` and that builtin base.
bool exception_ctor_is_builtin(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx);

// The flattened field list a dataclass's (value or reference) generated
// constructor takes, in constructor-argument order: every dataclass
// ancestor's own fields (recursively, base-first, reached through non-
// dataclass bases too), then this class's own fields, a redeclared field
// keeping its original position -- CPython's dataclass field order. Mirrors
// sema/checker.cpp's collect_dataclass_fields (duplicated here for the same
// reason dotted_prefix_and_leaf is: that helper is private to checker.cpp's
// BodyChecker).
// A generic argument (`int` in `list[int]`) as a full ResolvedType, its category looked up
// through `ctx` when given.
natpy::sema::ResolvedType resolved_type_of_type_arg(const natpy::sema::TypeId& id, const AnnotationContext* ctx);

std::vector<natpy::sema::ResolvedField> collect_value_type_fields(const natpy::sema::ClassInterface& ci,
                                                                    const AnnotationContext& ctx);

// C-escapes `value` and wraps it in double quotes: `foo"bar` -> `"foo\"bar"`.
// `"` `\` `\n` `\t` `\r` get their named escapes; every other byte < 0x20,
// byte 0x7f (DEL), and every byte >= 0x80 (non-ASCII/UTF-8 continuation
// bytes) is emitted as a fixed-3-digit octal escape (e.g. 0xC3 -> `\303`) so
// the emitted `.cpp` is pure ASCII and a following literal digit can never
// be maximal-munched into the escape -- everything else passes through
// verbatim.
std::string render_string_literal(const std::string& value);

// Number of Unicode codepoints in `value`, which is UTF-8 bytes. Equal to the
// number of `char32_t` code units the matching `U"..."` literal produces.
size_t utf8_codepoint_count(const std::string& value);

// Renders `value` as a `NatPy::rt::StaticStr` aggregate literal --
// `NatPy::rt::StaticStr{"caf\303\251", 5, 4}` -- pairing the escaped byte
// text (render_string_literal) with the exact byte count and codepoint
// count (utf8_codepoint_count), both known at compile time. Safe for a
// `value` carrying an embedded NUL with no special-casing: unlike a bare
// `const char*`, which decays from the literal and would truncate at the
// first NUL, `StaticStr::nbytes` is explicit, so the constant still spans
// the full byte range. The result binds directly to `str`/`StringStorage`'s
// `StaticStr` constructor and, via `StaticStr`'s implicit
// `operator std::string_view`, to every existing `std::string_view`
// comparison overload as well.
std::string render_static_str_literal(const std::string& value);

// `text`, a finished `.h`/`.cpp` of module `iface`, with `NatPy::` dropped before the runtime's namespace and those of
// root-level modules (cpp_text.h), except a name something nearer than `NatPy` has too.
std::string with_short_module_names(std::string text, const natpy::sema::ResolvedInterface& iface,
                                    const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces);

// The `str` object a literal denotes, as a `const Ref<str_type>&` every evaluation shares (strings.md §7).
std::string render_shared_str_literal(const std::string& value, const std::string& str_type);

// A `b"..."` literal as a `const Ref<bytes_type>&` every evaluation shares: `bytes_type` is a fully qualified class
// name, and `raw` holds one original byte (0-255) per char, which the first evaluation copies into the object.
std::string render_bytes_literal_expr(const std::string& raw, const std::string& bytes_type);

// Renders a double as a C++ literal that round-trips (always contains a '.'
// or an exponent so it is unambiguously a floating literal, e.g. `2` ->
// `"2.0"`).
std::string render_double_literal(double value);

// Whether a non-nullable integer type (a Python `int` or a native integer scalar, never `bool`) is
// signed; nullopt for any other type.
std::optional<bool> integer_signedness(const std::optional<natpy::sema::ResolvedType>& type);

// The C++ spelling of a non-nullable native numeric scalar type (`cython.float` -> "float"), or "".
std::string native_scalar_cpp_type(const std::optional<natpy::sema::ResolvedType>& type);

// Renders a numeric literal in the native C++ scalar `cpp_type` it adopts in arithmetic
// (primitives.md §2.1): `2.0f` for `float`, `static_cast<int32_t>(INT64_C(1))` for an integer.
std::string render_native_numeric_literal(const natpy::frontend::AstValue& value, const std::string& cpp_type);

// Renders an integer as a C++ literal whose own type is exactly `int64_t`
// (`INT64_C(...)`, <cstdint>), not the bare-decimal default of `int`/`long`
// a plain `std::to_string` would produce. NatPy's own int-typed params/
// locals are always explicitly `int64_t`, so a `long`-typed literal
// implicitly (and silently) converts there -- but a *generic* function/
// method's `T`-typed parameter has no declared type of its own for the
// compiler to convert against; T is deduced from the call-site argument's
// own type (plain C++ template argument deduction), so an un-suffixed `5`
// argument deduces `T = int`/`long`, not `int64_t`, mismatching every other
// `int64_t`-typed use of that same instantiation elsewhere in the program
// (generics.md §3). Used at every int-literal expression site (not the
// default-argument-value site in emit_header.cpp, which is a plain
// initializer, never a deduced position).
std::string render_int_literal(int64_t value);

// --- `Final[T]` module-constant constexpr lowering (final-constants.md) --
// A module-level `Final[T]` variable whose initializer is a genuine
// compile-time-constant expression -- an int/float/bool literal, a unary
// +/-/not/~ over one, or +,-,*,<<,>>,|,&,^ between two, or a bare reference
// to an *earlier* such constant in the same module -- and whose declared
// type is one of the three C++ literal-type primitives (int64_t/double/
// bool; nothing Reference-category, e.g. `str`, ever qualifies: those are
// always heap-allocated through `Ref<T>`/`StringStorage`, never usable in a
// constexpr initializer) is lowered directly to a real C++
// `inline constexpr` at namespace scope, instead of being routed through
// the lazy per-module `__natpy_init_module__` storage-buffer/placement-new
// machinery every other module var (Final or not) uses. A `constexpr`
// initializer is evaluated at compile time, so it needs none of that
// machinery's whole reason to exist -- guaranteeing this module's own
// direct imports finish constructing first (modules.md §6.4) -- which is
// also why eligibility is deliberately conservative: anything this walk
// doesn't recognize (a call, an attribute/subscript read, a name read from
// another module, Div/FloorDiv/Mod/Pow arithmetic with no single obvious
// C++ token) reports ineligible rather than guessing, and that variable
// still compiles correctly via the ordinary lazy path (Final's write-once
// enforcement is a semantic-layer check, sema/checker.cpp, independent of
// this codegen decision either way).
//
// Returns eligible variable names in source order (`typed.top_level`'s own
// order): each name is only inserted after every module-level name its own
// initializer reads by reference is already confirmed eligible and present
// in the returned set, so a caller emitting one `inline constexpr` per name
// in the order returned never forward-references a not-yet-declared one.
// Shared by both S6a (emit_header.cpp, which declares/defines these
// directly in the header) and S6b (emit_source.cpp, which must skip them
// entirely -- no storage buffer, no placement-new, nothing to define in the
// `.cpp`) so the two stages can never disagree about which vars this
// applies to.
//
// Beyond int/float/bool, a `Final` fixed-length tuple of such (and of nested such tuples) whose
// initializer is a tuple display of constant scalars is a `constexpr` too, rendered with explicit types
// (`std::tuple<double, double>{(-1.0), 0.0}`); `len(NAME)` of a `Final` fixed tuple declared here or
// imported (`from m import T`, `m.T`) folds to its arity wherever `len` is the builtin, so a `Final` such
// as `N = len(A) * len(B)` is a literal-valued constant too.
//
// The walk is over the module's outline AST (the same top-level `AnnAssign` statements the typed module
// holds) so the header emitter, the `.cpp` emitter and the driver, which each need the answer, share one
// computation. `all_interfaces` may be null (then only `len` of this module's own tuples folds).
struct ConstexprFinalDecl {
    std::string name;
    std::string text;  // the rendered initializer
};
std::vector<ConstexprFinalDecl> constexpr_final_module_decls(
    const natpy::frontend::ModuleOutline& outline, const natpy::sema::ResolvedInterface& iface,
    const std::map<std::string, natpy::sema::ResolvedInterface>* all_interfaces);
std::set<std::string> constexpr_eligible_final_module_vars(
    const natpy::frontend::ModuleOutline& outline, const natpy::sema::ResolvedInterface& iface,
    const std::map<std::string, natpy::sema::ResolvedInterface>* all_interfaces);

// True for a `Final` type that can be a `constexpr` (a scalar or an eligible tuple, see above).
bool is_constexpr_final_type(const natpy::sema::ResolvedType& type);

// A constexpr tuple type whose slots all spell the same C++ type (`tuple[float, float]` x N, nested tuples of
// one shape included): that element type's C++ text, and the slot count. The header emitter gives such a `Final`
// a companion `<name>__natpy_arr` (`std::array<E, N>`), which a runtime-indexed `T[i]` reads (tuple.md §4).
// Nullopt for a heterogeneous, empty or non-constexpr-tuple type.
struct HomogeneousTupleShape {
    std::string element_text;
    size_t count = 0;
};
std::optional<HomogeneousTupleShape> constexpr_homogeneous_tuple_shape(const natpy::sema::ResolvedType& type);

// Resolves a bare `Name` expression (e.g. a parameter default `= _COUNT`) to
// a module-level `Final[int|float|bool]` constant's rendered value, when
// `name_node` names one and that constant is itself constexpr-eligible per
// `constexpr_eligible_final_module_vars`' own rules (walked here directly
// over `ctx.outline`'s raw AST, since callers of this -- default-argument
// codegen -- only ever have an AnnotationContext, not a TypedModule).
// Returns nullopt for anything else (unknown name, non-Final, non-scalar
// type, non-compile-time-constant initializer, or no ctx available) so
// callers keep their pre-existing `{}` fallback unchanged in that case.
//
// `owner_module`, when non-null and different from `ctx`'s own module (its
// `own_interface->dotted_name`), names the module `name_node` actually lives
// in -- needed when the default expression being rendered was borrowed from
// a DIFFERENT module than the one we're emitting into (a synthesized
// delegating constructor's declaration reusing an ancestor class's own
// Final-constant-defaulted param, emit_header.cpp's find_inherited_init: the
// Name only resolves in the declaring module's own scope, never the
// subclass's). In that case this consults `ctx.all_interfaces`' driver-
// precomputed `ResolvedInterface::constexpr_final_var_text` map (built for
// every module, not just the caller's own -- see driver.cpp) instead of
// walking raw AST, which only ever sees `ctx.outline`'s own module. Omitted
// (or equal to `ctx`'s own module) preserves the original same-module
// raw-AST walk unchanged.
std::optional<std::string> render_final_name_default(const natpy::frontend::AstNode& name_node,
                                                       const AnnotationContext& ctx,
                                                       const std::string* owner_module = nullptr);

// --- Keyword-only parameter struct/bitfield lowering ---------------------
// docs/03-semantics/functions-and-calls.md's keyword-only-parameter section:
// a function/method with one or more `ParamKind::KeywordOnly` parameters
// (the `*` marker) gets its keyword-only parameters bundled into one
// synthesized C++ struct -- a `uint32_t` presence bitmask plus one field per
// keyword-only parameter -- passed as the trailing argument, instead of each
// keyword-only parameter becoming its own trailing C++ default argument
// (which cannot express a *required* keyword-only parameter following a
// *defaulted* ordinary parameter -- C++ default arguments must be a trailing
// suffix, but CPython has no such ordering constraint among keyword-only
// parameters).

// True iff any parameter in `params` is keyword-only.
bool has_keyword_only_params(const std::vector<natpy::sema::ResolvedParam>& params);

// The keyword-only parameters of `params`, in declaration order (bit 0 of
// the presence mask corresponds to the first entry here, bit 1 the second,
// etc).
// The first parameter index that may carry a C++ default argument: one past the last parameter with
// no Python default (a `*args`/`**kwargs` aside). C++ needs every parameter after a defaulted one to be
// defaulted too, so when an unbundled required keyword-only parameter follows a defaulted one, the
// defaults ahead of it are dropped -- every call site binds those parameters explicitly anyway
// (render_bound_args substitutes an omitted one's default).
size_t first_cpp_default_param_index(const std::vector<natpy::sema::ResolvedParam>& params);

std::vector<const natpy::sema::ResolvedParam*> collect_keyword_only_params(
    const std::vector<natpy::sema::ResolvedParam>& params);

// Deterministic, collision-free name for the synthesized struct type.
// - Free function `foo`: namespace-scope struct `foo__KwOnly`, emitted right
//   next to `foo`'s own declaration -- collision-free because the module's
//   own function registry is keyed purely by name (AGENTS.md/known-gaps.md
//   #1), so two free functions never share a name within one module.
// - Method `bar`: `bar__KwOnly`, but declared *nested inside its own class*
//   (a public member struct), so C++'s own class-scope lookup keeps it
//   collision-free across unrelated classes/methods with the same name --
//   no manual mangling needed.
std::string kwonly_struct_name(const std::string& function_or_method_name);

// Which of `type_params` (a generic function's/method's OWN type params --
// never the enclosing class's, which the struct always reaches implicitly
// by being declared/used from inside that class's own scope) are actually
// referenced by at least one keyword-only parameter's type in `params`.
// A non-empty result disqualifies this function/method from bundling at
// all (kwonly_struct_usage_name): a call site that OMITS such a keyword-
// only parameter has no real value of the relevant shape to construct the
// bundle literal from (its placeholder is a bare default sentinel, e.g.
// `std::nullopt`, not a genuine `std::optional<std::function<U(T)>>`), so
// there is no sound way to spell that struct's own type argument there --
// neither a call site's own name for the callee's type parameter (an
// ordinary/explicit-generic call site has none) nor C++20 aggregate CTAD
// (which needs a real value of the right shape to deduce from) works. The
// common case -- a generic callee whose keyword-only parameters don't
// happen to mention its own type parameter, e.g. `random.choices[T]`'s
// `k`/`weights` -- has an empty result and bundles normally, the struct
// staying a perfectly ordinary, never-templated nested/namespace-scope
// type (this owner's own type parameters, unlike the enclosing class's,
// are simply never in scope inside the struct at all).
std::vector<natpy::sema::ResolvedTypeParam> kwonly_struct_relevant_type_params(
    const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
    const std::vector<natpy::sema::ResolvedParam>& params);

// True iff an OPTIONAL (has_default) keyword-only parameter's type mentions
// one of `type_params` -- the one shape kwonly_struct_usage_name refuses to
// bundle at all (see its own doc comment: an omitted call site's
// placeholder value doesn't structurally match the templated field's real
// type, so C++20 aggregate CTAD can't deduce the struct's own template
// argument there). A *required* keyword-only parameter referencing an
// owner's own type parameter is fine either way -- every call always
// supplies a genuinely-typed value.
// See type_mapping.cpp: a `type[T]` descriptor slot spells T as the bare class.
bool type_param_used_as_type_descriptor(const std::string& name,
                                         const std::vector<natpy::sema::ResolvedParam>* params);

bool kwonly_struct_has_unsound_optional_type_param(const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                                    const std::vector<natpy::sema::ResolvedParam>& params);

// True iff this function's/method's keyword-only-parameter bundle must NOT
// be offered at all: either kwonly_struct_has_unsound_optional_type_param's
// own case, or -- when `nested_in_generic_class` -- the struct would need
// its own template parameters (kwonly_struct_relevant_type_params non-
// empty) while ALSO nesting inside an already-generic class. That specific
// double-nested-template shape (`template<typename T> class Box { ...
// template<typename U> struct method__KwOnly { ... }; ... };`) hits a real
// C++20 aggregate-CTAD limitation in at least one compiler this project
// targets (Apple clang 16 rejects `Box<int64_t>::method__KwOnly{...}` with
// "no viable constructor or deduction guide") -- confirmed NOT to reproduce
// one level shallower (an ordinary generic method on a non-generic class)
// or for a namespace-scope generic free function, both of which still
// bundle normally.
bool kwonly_struct_bundle_disqualified(const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                        const std::vector<natpy::sema::ResolvedParam>& params,
                                        bool nested_in_generic_class);

// `name__KwOnly` when eligible (!kwonly_struct_bundle_disqualified), or ""
// when not -- callers already treat "" as "don't bundle, fall back to
// individual trailing default params" (the same sentinel `has_keyword_only_
// params(params) == false` already uses), so a caller can pass this result
// straight through without a separate eligibility check. `nested_in_
// generic_class`: true for a method whose enclosing class has its own type
// parameters; false for a free function or a method on a non-generic class.
std::string kwonly_struct_usage_name(const std::string& function_or_method_name,
                                      const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                      const std::vector<natpy::sema::ResolvedParam>& params,
                                      bool nested_in_generic_class = false);

// True iff `id` (or any nested generic argument of it) is/mentions a bare
// type parameter (`is_type_param`) -- i.e. `id`'s own C++ spelling would be
// a dependent name were it written inside a template. Used by
// emit_source.cpp's kwonly_call_struct_type to decide whether a call site's
// `Class<Args>::name__KwOnly` qualifier needs a leading `typename` (only
// required/legal when the qualifier is genuinely dependent on the
// enclosing generic function's/method's own template parameter -- an
// unconditional `typename` would be rejected on a manifestly non-dependent
// qualifier, e.g. a concrete `list<int64_t>::` reached from inside some
// unrelated generic body).
bool type_id_references_any_type_param(const natpy::sema::TypeId& id);

// The presence-bitmask field's name, shared by every synthesized struct.
inline std::string kwonly_bitmask_field_name() { return "__kw_present"; }

// The name of the trailing struct-typed function/method parameter that
// carries the bundle (the parameter itself, not the struct type).
inline std::string kwonly_arg_name() { return "__kw"; }

// A walrus (`:=`) target nested inside a `super().__init__()` argument (known-gaps.md's
// walrus-in-super-init-arg fix, emit_source.cpp's emit_constructor/emit_delegating_walrus_ctor):
// every such target, however many are nested inside each other, is bundled into ONE
// std::tuple, computed exactly once by the ordinary delegating overload and forwarded as a
// single extra trailing argument -- these name that argument and its deduced template type
// parameter, shared between emit_header.cpp's declaration and emit_source.cpp's definition.
inline std::string walrus_tuple_arg_name() { return "__natpy_walrus"; }
inline std::string walrus_tuple_type_param_name() { return "__NatPyWalrusTuple"; }

// A `__vbase_arg_*` helper (emit_header.cpp's collect_vbase_arg_helper_specs, emit_source.cpp's
// matching definition) is a `static` member function -- required by C++'s virtual-base-init rule
// (a deeper subclass must be able to recompute a virtual base's constructor arguments itself,
// before `this` of the intermediate class declaring the helper exists) -- so it has no `this` of
// its own, yet its body is a verbatim copy of an expression that was originally rendered inside
// an ordinary (non-static) constructor, where a bare `self` renders as the literal text `this`
// (is_bare_self_or_cls_name's `this`/`NatPy::rt::natpy_self_ref(this)` renderings). This extra
// trailing parameter carries "the instance under construction" into the helper -- every call
// site (always emitted inside some real, non-static constructor: either the declaring class's
// own, or a deeper subclass's via collect_transitive_vbase_inits) passes its own real `this`,
// implicitly upcast to the helper-declaring class's pointer type by ordinary C++ base-pointer
// conversion -- and the helper's body substitutes this parameter's name for every literal `this`
// token the copied expression contains, the same textual-marker approach already used for a
// walrus target's own value (see this file's own `walrus_tuple_arg_name`).
inline std::string vbase_arg_self_param_name() { return "__natpy_vbase_self"; }

}  // namespace natpy::codegen
