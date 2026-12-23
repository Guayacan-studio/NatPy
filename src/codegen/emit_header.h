// emit_header.h -- S6a: header emission (see
// docs/04-compiler-internals/pipeline.md "S6a -- Header emission" and
// docs/99-codegen-reference/mapping-tables.md).
//
// Renders a module's `<module>.h` content from its ResolvedInterface (S4's
// output) plus its ModuleOutline's import list *only* -- never the typed
// bodies (those are S6b's job, emit_source.h). The whole build's resolved
// interfaces are threaded through too (`all_interfaces`) so cross-module base
// classes / field types can be classified (value vs. reference) precisely --
// driver.cpp already has the full map sitting around after S4, so there is no
// reason to route header emission through the narrower per-import view S4
// itself uses internally.
#pragma once

#include <map>
#include <string>

#include "../frontend/outline.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"
#include "type_mapping.h"

namespace natpy::codegen {

// Renders the full `<module>.h` text for `iface` (see modules.md §1 for the
// namespace/include shape). `outline` supplies the import list (S2's own
// artifact -- the syntactic edges S6a lowers to `#include` + `using`).
// `typed` is this module's own Typed Module IR (S5's output, otherwise an
// S6b-only input) -- needed here too because a generic class's/function's
// entire body is emitted header-only (generics.md §4: C++ templates can't be
// split across `.h`/`.cpp`), via emit_source.h's render_generic_definition, and so is an `@__inline__` member's
// (render_header_inline_definition).
// `emit_line_directives`: forwarded to render_generic_definition (emit_source.h)
// for the generic class/function bodies spliced in here -- see cli.md's
// `--no-line-directives`. Default true; the driver passes
// `!config.no_line_directives`.
// `out_cpp_definitions`, when non-null, receives the per-class `type`
// descriptor definitions (each non-generic class's `type::type()` constructor
// and its `s__class__()` singleton body) that this header then declares
// without defining. The caller must splice that text into the same module's
// generated `.cpp` (emit_source's `type_descriptor_definitions` parameter);
// passing null keeps every definition inline in the header instead. Moving
// them out is what stops a consumer TU from instantiating `natpy_make_ref<type>`
// -- and the whole SGCL allocator template chain behind it -- once per class
// of every module it `#include`s, used or not. Generic classes are exempt:
// a C++ template's members can't be split across `.h`/`.cpp` (generics.md §4).
// `library_name`, when non-empty, is the library the module belongs to (`--lib-name`): every declaration whose
// definition lands in the module's .cpp is marked with its `NATPY_API_<lib>` macro, which the header defines
// (library_api_prologue, shared-libraries.md I7). Empty leaves the header free of export macros.
// `forward_decl_imports` (`-fforward-decl-imports`) lets the header forward-declare an imported class it only
// declares references to instead of including the importing module's header (header_deps.h); it needs
// `out_cpp_definitions`, the out-of-line constructor and destructor of a class holding such a reference landing there.
std::string emit_header(const natpy::sema::ResolvedInterface& iface, const natpy::frontend::ModuleOutline& outline,
                         const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces,
                         const natpy::ir::TypedModule& typed, bool emit_line_directives = true,
                         std::string* out_cpp_definitions = nullptr, const std::string& library_name = "",
                         bool forward_decl_imports = false);

// ---------------------------------------------------------------------- //
// Shared helpers -- reused by emit_source.cpp (S6b) so header declarations
// and source definitions agree on exactly the same spellings. Class-name /
// field-collection / class-lookup helpers live in type_mapping.h
// (qualified_class_name, find_class_interface, collect_value_type_fields);
// these are the dunder-naming and override-detection helpers specific to
// class-body shape.
// ---------------------------------------------------------------------- //

// Maps a Python dunder method name to its emitted C++ member name
// (operators-dunders.md §1/§3, mapping-tables.md §3):
//   - value types: dunders become real C++ operators (`operator==`, ...).
//   - reference types: arithmetic/subscript dunders become `*_impl` methods
//     (paired with free glue operators for the reflected arithmetic pairs);
//     comparison/unary dunders become real operators directly.
//   - anything not in the table (a regular method name, `__init__`, ...) is
//     returned unchanged.
std::string cpp_method_name(const std::string& python_name, bool is_value_type);

// True for a Python dunder this compiler gives free-glue-operator treatment
// to on reference types (operators-dunders.md §3): the arithmetic add/sub/
// mul pairs plus their reflected forms, and getitem/setitem.
bool is_glue_dunder(const std::string& python_name);

// `@__inline__` (cpp-glue.md): a non-generic free function whose definition is emitted in the module's header, as a
// C++ `inline` definition, so every includer -- another module, another library bundle -- can inline it. A generic
// function is header-only already and an overloaded one is rejected by S4 (validate.cpp's check_inline_members).
bool function_defined_in_header(const natpy::sema::ResolvedFunction& fn);

// The member counterpart: `m` of the non-generic class `ci` is declared in the class body and defined after every
// declaration of the header (`inline R C::m(...) {...}`). Same predicate on the header and the `.cpp` side, which
// then emits no out-of-line definition.
bool member_defined_in_header(const natpy::sema::ClassInterface& ci, const natpy::sema::ResolvedFunction& m);

// True iff `ci` declares a method named `name` directly (no base recursion).
bool has_own_method(const natpy::sema::ClassInterface& ci, const std::string& name);

// value-vs-reference.md §2a: returns `ci`'s own `__init__` when `ci` is a
// `@value_type` class that declares one -- the struct's constructor, in place
// of the mechanical field one. Else nullptr.
const natpy::sema::ResolvedFunction* value_type_custom_init(const natpy::sema::ClassInterface& ci);

// Whether a reference `ci` is built empty and its `__init__` run on it (`natpy_make_init`), rather than by the field
// constructor of a dataclass (`natpy_make_ref`).
bool constructs_through_init(const natpy::sema::ClassInterface& ci, const AnnotationContext& ctx);

// `<Module>::<Enum>__natpy_<what>`, a free helper of an erased enum, qualified by the enum's own module: no `using`
// alias names it.
std::string erased_enum_helper(const natpy::sema::ClassInterface& eci, const char* what, const std::string& current_module);

// Searches `ci`'s own methods, then its bases' (recursively, cycle-guarded)
// -- mirrors checker.cpp's find_method_in_class_or_bases, duplicated here (a
// handful of lines) since that one is private to sema/checker.cpp.
const natpy::sema::ResolvedFunction* find_method_recursive(const natpy::sema::ClassInterface& ci,
                                                             const std::string& name, const AnnotationContext& ctx);

// True iff some base of `ci` (recursively) declares a method named `name` --
// used to decide whether an override's C++ declaration needs `override`.
bool base_declares_method(const natpy::sema::ClassInterface& ci, const std::string& name,
                           const AnnotationContext& ctx);

// True iff `m` is a generator-shaped method (`is_generator`, compiled to a
// literal `GeneratorImpl<T>` return type per control-flow.md §3) that shares
// its name with a method some base of `ci` already declares.
// `GeneratorImpl<T>` (the hand-written RT coroutine-handle type,
// runtime/include/natpy_rt/generator.h) has no inheritance relationship with
// anything a compiled Python class could declare, so a generator's *own*
// raw return type is never a covariant return of whatever the base method
// declares -- and C++ has no "same name, unrelated return type, silently
// hides instead of overrides" mode for a virtual base method: any derived
// declaration with the same name and parameter list as a base's virtual
// member is itself implicitly virtual and must satisfy covariant-return
// compatibility, on pain of a hard compile error, regardless of whether
// `override` is spelled out.
//
// When this is true and generator_adapter_applicable (below) is also true,
// the method is NOT actually emitted as a name collision at all: codegen
// synthesizes a real, covariant override under the *original* name (see
// emit_header.cpp's emit_ref_class) that wraps the coroutine's result in
// natpy_stdlib/builtins.py's `Generator[T]` class -- a real, compiled
// `Iterator[T]` that adapts one `GeneratorImpl<T>` via the class-body
// `__emit_cpp__` mechanism (docs/04-compiler-internals/cpp-glue.md) -- so
// ordinary virtual dispatch through an `Iterable[T]`/`Iterator[T]`-typed
// reference genuinely works (real Liskov substitution, not merely a
// same-concrete-type special case). Only when generator_adapter_applicable
// is false (the base method's return type isn't the well-known
// `Iterator[T]` shape `Generator[T]` implements) does the method fall back
// to being emitted under a distinct, non-virtual name
// (generator_override_cpp_name) that merely avoids the compile error
// without restoring polymorphism -- a narrower, documented gap.
bool generator_hides_base_method(const natpy::sema::ClassInterface& ci, const natpy::sema::ResolvedFunction& m,
                                  const AnnotationContext& ctx);

// True iff generator_hides_base_method(ci, m, ctx) AND the base method `m`
// overrides declares a return type this compiler recognizes as the
// `Iterator[T]` shape (module `builtins`, name `Iterator`, from
// natpy_stdlib/builtins.py) -- the one interface `Generator[T]`
// (natpy_stdlib/builtins.py) adapts a `GeneratorImpl<T>` coroutine to,
// since `GeneratorImpl<T>`'s own STL-shaped iteration
// (begin()/end()/operator++/operator*) structurally matches
// `Iterator[T]`'s `__next__() -> bool` / `__value__() -> T` pair one-to-one.
// Gates whether emit_ref_class synthesizes the `Generator[T]`-wrapping
// forwarding override (see generator_hides_base_method's doc comment) or
// falls back to the bare rename.
bool generator_adapter_applicable(const natpy::sema::ClassInterface& ci, const natpy::sema::ResolvedFunction& m,
                                   const AnnotationContext& ctx);

// The distinct C++ member name a generator-shaped method's own coroutine
// body is emitted under -- always applied when generator_hides_base_method
// is true (regardless of whether the adapter path is taken), since the
// coroutine-returning method can never itself be named after the base slot.
// When generator_adapter_applicable is also true, the *original* name is
// separately re-emitted as a real forwarding override that wraps this
// method's result in `Generator[T]`; when it isn't, the original name is
// left unemitted and call sites must resolve to this renamed method instead
// (emit_source.cpp's call-site resolution branch).
std::string generator_override_cpp_name(const std::string& cpp_name);
// The member template holding the body of `ci`'s own dispatched generic method `m` (generics.md §4a), `cpp_name` itself
// being the one the root class dispatches from; `cpp_name` unchanged for any other method.
std::string dispatched_body_cpp_name(const natpy::sema::ClassInterface& ci, const natpy::sema::ResolvedFunction& m, const std::string& cpp_name,
                                     const AnnotationContext& ctx);

// An override whose declared return class is narrower than the base method's (`def make(self) -> Sub`
// over `def make(self) -> Base`) cannot be a C++ override: `Ref<Sub>` is not covariant with `Ref<Base>`
// (docs/01-type-system/classes-inheritance.md §5a). The narrowing method is emitted under the hidden name
// `<name>_covariant<depth>` (`depth` counts the narrowings along its override chain), plus a forwarding
// override of the previous slot under the base's return type; a call through a receiver whose method has
// depth > 0 names the hidden slot, so it keeps the narrow type.
struct CovariantSlot {
    int depth = 0;
    int base_depth = 0;
    std::string base_return;  // the previous slot's C++ return type (meaningful when depth > base_depth)
};
CovariantSlot covariant_slot(const natpy::sema::ClassInterface& owner, const natpy::sema::ResolvedFunction& m,
                              const AnnotationContext& ctx, const std::string& current_module, int budget = 64);
std::string covariant_cpp_name(const std::string& cpp_name, int depth);
// The C++ member name a call of `attr` through a receiver of class `recv` uses.
std::string covariant_call_name(const natpy::sema::ClassInterface& recv, const std::string& attr,
                                 const std::string& cpp_name, const AnnotationContext& ctx,
                                 const std::string& current_module);

// Renders a parameter's C++ *default value* expression from its raw default
// syntax (functions-and-calls.md §2): `None`, a primitive literal, or a
// constructor call (routed through `natpy_make_ref<T>(...)` for Ref/NullableRef
// passing, using `bare_reference_inner_type` -- not the raw callee name --
// so `list()`/`dict()` defaults spell the right `ListCollection<T>`/
// `DictCollection<K,V>` construction, not just plain class names). Used both
// for an ordinary (non-hoisted) inline C++ default argument and, for a
// hoisted default (`ResolvedParam::should_hoist_default`), as the
// initializer expression for that parameter's once-per-def `static` cell
// (emit_source.cpp) -- the *value* construction is identical either way,
// only where it's written differs. `ctx`, when non-null, lets the rendered
// inner type names use the .cpp emitter's local aliases (`Ref<str>` over
// `Ref<NatPy::builtins::str>`); the header emitter leaves it null so its
// declarations stay fully-qualified.
// `owner_module`, when non-null, is the module `p`'s own default-value AST
// actually lives in -- ordinarily the same as `current_module` (a param
// default is normally rendered in the module that declares it), but not for
// a synthesized delegating constructor's declaration (a class with no own
// `__init__`, emit_header.cpp's find_inherited_init), which borrows an
// ancestor class's `ResolvedParam` list verbatim while being emitted into
// the SUBCLASS's own module -- a `Name` default referencing a `Final`
// constant only resolves in the ancestor's own module scope. Threaded down
// into render_final_name_default (type_mapping.cpp); every other default
// shape ignores it. Omitted (or equal to `current_module`) is a no-op.
std::string render_default_value_expr(const natpy::sema::ResolvedParam& p, const std::string& current_module,
                                      const AnnotationContext* ctx = nullptr,
                                      const std::string* owner_module = nullptr);

// The once-evaluated default cells (ResolvedParam::default_cell, functions-and-calls.md §6) that `fn` -- with its
// overloads -- declares in this module: one parameter per cell, the first variant that names it.
std::vector<const natpy::sema::ResolvedParam*> own_default_cells(const natpy::sema::ResolvedFunction& fn,
                                                                 const std::string& current_module);
// Declares each of those cells' accessor (`T& <cell>();`), defined in the module's .cpp.
void emit_default_cell_decls(std::ostream& out, const natpy::sema::ResolvedFunction& fn, const AnnotationContext& ctx);

// A dataclass field's default comes from its class's `static __natpy_default_<field>()`
// helper (emit_dataclass_default_helpers): the constructor's own C++ default argument and
// every call site that omits the field mid-list (emit_source.cpp's render_bound_args) call it
// through `owner` -- the class being constructed, generic arguments included -- so the
// default expression is rendered exactly once, in its own module.
std::string dataclass_default_helper_name(const std::string& field_name);

// The nearest proper ancestor whose synthesized dataclass `__init__` constructs `ci` -- `ci`
// declares no `__init__` and is no dataclass itself, and neither is any class in between -- or
// nullptr. Such a class inherits that constructor, as in CPython.
const natpy::sema::ClassInterface* inherited_dataclass_ctor_owner(const natpy::sema::ClassInterface& ci,
                                                                  const AnnotationContext& ctx);
std::string render_dataclass_default_call(const natpy::sema::TypeId& owner, const std::string& field_name,
                                          const std::string& current_module, const AnnotationContext* ctx);

// The C++ signature type to render for parameter `p`: ordinarily
// `cpp_param_type(p.type, ...)`, but for a hoisted default
// (`should_hoist_default`) always `NullableRef<T>` regardless of `p`'s own
// nullability -- the nullptr sentinel this phase's body prologue tests
// against (functions-and-calls.md §6). `Ref<T>`'s constructors reject
// `nullptr` outright (see runtime/include/natpy_rt/object.h), so a hoisted
// parameter's C++ ABI type must be nullable even when its NatPy-level type
// is a non-nullable `list[int]`-shaped reference type.
std::string param_signature_cpp_type(const natpy::sema::ResolvedParam& p, const std::string& current_module,
                                      const AnnotationContext* ctx = nullptr);

// The C++ return type to render for `fn` -- `Generator<T>` (T =
// `fn.element_type`, control-flow.md §3) when `fn.is_generator`; otherwise
// `void` for `fn.returns_none`, else `cpp_storage_type(fn.return_type, ...)`.
// Shared by emit_header.cpp (declarations/forward-decls) and
// emit_source.cpp (out-of-line definitions) so both agree on exactly the
// same spelling. `ctx`, when non-null, lets the emitted type use the .cpp
// emitter's local aliases; the header emitter leaves it null so declarations
// stay fully-qualified.
std::string render_return_type(const natpy::sema::ResolvedFunction& fn, const std::string& current_module,
                               const AnnotationContext* ctx = nullptr);

// Renders the synthesized keyword-only-parameter bundle struct declaration
// for `params` (see type_mapping.h's "Keyword-only parameter struct/bitfield
// lowering" section) -- one `uint32_t` presence bitmask field plus one field
// per keyword-only parameter, in declaration order. Returns the empty string
// when `params` has no keyword-only parameters at all, so callers can
// unconditionally splice the result without checking first. `owner_name` is
// the function/method's own Python name (kwonly_struct_name's input);
// `indent` is prefixed on every emitted line (callers own the surrounding
// indentation level -- "" at namespace scope, "    " nested one level inside
// a class body).
std::string render_kwonly_struct_decl(const std::vector<natpy::sema::ResolvedParam>& params,
                                      const std::string& owner_name, const std::string& current_module,
                                      const std::string& indent, const AnnotationContext* ctx = nullptr,
                                      const std::vector<natpy::sema::ResolvedTypeParam>& owner_type_params = {},
                                      bool nested_in_generic_class = false);

}  // namespace natpy::codegen
