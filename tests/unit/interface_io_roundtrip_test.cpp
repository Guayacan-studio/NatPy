// interface_io_roundtrip_test.cpp -- asserts that serialize_interface() /
// deserialize_interface() (src/sema/interface_io.{h,cpp}) round-trip a
// ResolvedInterface's concrete (non-generic, non-defaulted-parameter)
// surface exactly, which is the correctness bar library-bundles.md §5.3
// sets for the `.ntpi` format. Hand-builds a representative
// ResolvedInterface directly (a class with a field/method/enum/base, a free
// function, a module variable, a type alias, a symbol-table entry) rather
// than going through the parser/resolver -- this is a serialization unit
// test, not a compiler-pipeline test.
//
// Not wired into tests/harness/run_tests.py (that harness drives whole
// `natpy` invocations over .py fixtures, per testing.md; this is a plain
// C++ unit test of one src/ translation unit) -- registered directly as its
// own SCons-built/run executable instead (see builder/scons_main.py's
// test_cpp step).

#include <cstdio>
#include <memory>

#include "../../src/sema/interface_io.h"
#include "test_check.h"

using natpy::sema::ClassInterface;
using natpy::sema::DecoratorCustomArg;
using natpy::sema::DecoratorSchema;
using natpy::sema::EnumKind;
using natpy::sema::EnumValueShape;
using natpy::sema::ParamPassing;
using natpy::sema::PropertyInfo;
using natpy::sema::ResolvedBase;
using natpy::sema::ResolvedEnumMember;
using natpy::sema::ResolvedField;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedParam;
using natpy::sema::ResolvedType;
using natpy::sema::SymbolEntry;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;
using natpy::sema::deserialize_interface;
using natpy::sema::serialize_interface;

namespace {

TypeId make_type_id(std::string name) {
    TypeId id;
    id.name = std::move(name);
    return id;
}

ResolvedType make_resolved_type(const std::string& name, TypeCategory category) {
    ResolvedType t;
    t.id = make_type_id(name);
    t.category = category;
    return t;
}

const natpy::frontend::AstNode* make_int_constant(int64_t value) {
    auto* node = new natpy::frontend::AstNode("Constant", {});
    node->set_field("value", natpy::frontend::AstValue(value));
    return node;
}

ResolvedInterface build_sample_interface() {
    ResolvedInterface iface;
    iface.dotted_name = "mypkg.shapes";
    iface.fp_iface = 0xDEADBEEFCAFEULL;
    iface.constexpr_final_var_text["LIMIT"] = "7";
    iface.final_ints["LIMIT"] = -7;

    ClassInterface cls;
    cls.name = "Point";
    cls.id = make_type_id("Point");
    cls.category = TypeCategory::Reference;
    cls.is_final = true;
    cls.match_args = std::vector<std::string>{"x", "y"};  // format 47
    cls.field_defaults_nothrow = true;  // format 28
    cls.cpp_includes = {natpy::frontend::CppIncludeSpec{"extra.h", {}}};
    cls.emit_cpp = {"// raw splice"};

    ResolvedBase base;
    base.id = make_type_id("object");
    base.category = TypeCategory::Reference;
    cls.bases.push_back(base);

    ResolvedField field;
    field.name = "x";
    field.type = make_resolved_type("int", TypeCategory::Value);
    cls.fields.push_back(field);

    ResolvedFunction method;
    method.name = "sum";
    method.return_type = make_resolved_type("int", TypeCategory::Value);
    ResolvedParam param;
    param.name = "self";
    param.type = make_resolved_type("Point", TypeCategory::Reference);
    param.passing = ParamPassing::Ref;
    method.params.push_back(param);
    cls.methods.push_back(method);
    // a class-body `type AP = _PointAP` (format 26)
    cls.type_aliases.emplace("AP", make_resolved_type("_PointAP", TypeCategory::Value));


    PropertyInfo prop;
    prop.name = "double_x";
    prop.value_type = make_resolved_type("int", TypeCategory::Value);
    prop.getter = 0;
    cls.properties.push_back(prop);

    cls.enum_kind = EnumKind::None;
    cls.enum_value_shape = EnumValueShape::AllInt;
    ResolvedEnumMember member;
    member.name = "ORIGIN";
    member.value_type = make_resolved_type("int", TypeCategory::Value);
    member.int_value = 0;
    cls.enum_members.push_back(member);  // exercised even though enum_kind == None

    iface.classes.emplace("Point", cls);

    ResolvedFunction free_fn;
    free_fn.name = "distance";
    free_fn.return_type = make_resolved_type("float", TypeCategory::Value);
    free_fn.is_static = true;
    // Exercises the format-5 ResolvedFunction::is_final field (cross-module
    // @final-method enforcement, validate.cpp's check_final_not_violated).
    free_fn.is_final = true;
    // The format-28 noexcept spec and S5.7 facts.
    free_fn.noexcept_spec = natpy::frontend::NoexceptSpec::Off;
    free_fn.nothrow = true;
    free_fn.gen_body_nothrow = true;
    free_fn.defaults_nothrow = true;
    free_fn.noexcept_inferred = true;
    free_fn.is_noreturn = true;  // format 32
    // A borrowed reference parameter -- exercises the format-4
    // ResolvedParam::ownership field.
    ResolvedParam borrowed_p;
    borrowed_p.name = "p";
    borrowed_p.type = make_resolved_type("Point", TypeCategory::Reference);
    borrowed_p.passing = ParamPassing::Ref;
    borrowed_p.ownership = natpy::sema::ParamOwnership::Borrowed;
    free_fn.params.push_back(borrowed_p);
    iface.functions.emplace("distance", free_fn);

    // A union-parameter function expanded into one overload per arm (unions.md): only the arm the default
    // belongs to (`str`, for `x: int | str = "a"`) keeps `has_default`; the implementation entry's own params
    // carry the first arm's type.
    ResolvedFunction expanded;
    expanded.name = "pick";
    expanded.return_type = make_resolved_type("int", TypeCategory::Value);
    expanded.is_union_expansion = true;
    ResolvedParam impl_param;
    impl_param.name = "x";
    impl_param.type = make_resolved_type("int", TypeCategory::Value);
    impl_param.has_default = true;
    expanded.params.push_back(impl_param);
    for (size_t arm = 0; arm < 2; ++arm) {
        ResolvedFunction ov = expanded;
        ov.overloads.clear();
        ov.is_union_expansion = false;
        ov.is_overload = true;
        ov.overload_index = arm;
        ov.params[0].type = arm == 0 ? make_resolved_type("int", TypeCategory::Value)
                                     : make_resolved_type("str", TypeCategory::Reference);
        ov.params[0].passing = arm == 0 ? ParamPassing::ByValue : ParamPassing::Ref;
        ov.params[0].has_default = arm == 1;
        ov.params[0].default_expr = arm == 1 ? make_int_constant(0) : nullptr;
        if (arm == 1) ov.cpp_suffix = "__natpy_overload_1";  // format 33
        expanded.overloads.push_back(ov);
    }
    iface.functions.emplace("pick", expanded);

    DecoratorSchema decorator;
    decorator.name = "trace";
    decorator.defining_module = "mypkg.decorators";
    decorator.origin_name = "trace";
    decorator.func_param = "func";
    decorator.wrapper_param = "wrapper";
    decorator.args_param = "args";
    decorator.kwargs_param = "kwargs";
    decorator.return_var = "R";
    decorator.is_factory = true;
    decorator.has_wraps = true;
    decorator.custom_args.push_back(DecoratorCustomArg{"label", nullptr, nullptr});
    decorator.custom_args.push_back(DecoratorCustomArg{"level", nullptr, make_int_constant(2)});
    decorator.read_metadata = {"__name__", "__module__"};
    iface.decorators.emplace("trace", decorator);

    iface.variables.emplace("ORIGIN", make_resolved_type("Point", TypeCategory::Reference));
    iface.type_aliases.emplace("IntAlias", make_resolved_type("int", TypeCategory::Value));

    SymbolEntry entry;
    entry.module = "mypkg.shapes";
    entry.name = "Point";
    iface.symbol_table.emplace("Point", entry);

    return iface;
}

bool resolved_type_eq(const ResolvedType& a, const ResolvedType& b) {
    return a.id.module == b.id.module && a.id.name == b.id.name && a.category == b.category &&
           a.nullable == b.nullable && a.is_none_marker == b.is_none_marker &&
           a.is_type_param == b.is_type_param && a.is_generator == b.is_generator &&
           a.is_native_cpp == b.is_native_cpp && a.is_final == b.is_final;
}

}  // namespace

int main() {
    ResolvedInterface original = build_sample_interface();
    std::string wire = serialize_interface(original);

    std::vector<natpy::diagnostics::Diagnostic> diagnostics;
    std::optional<ResolvedInterface> roundtripped = deserialize_interface(wire, diagnostics);

    NATPY_CHECK(diagnostics.empty());
    NATPY_REQUIRE(roundtripped.has_value());

    const ResolvedInterface& r = *roundtripped;
    NATPY_CHECK_EQ(r.dotted_name, original.dotted_name);
    NATPY_CHECK_EQ(r.fp_iface, original.fp_iface);
    NATPY_CHECK(r.constexpr_final_var_text == original.constexpr_final_var_text);  // format 27
    NATPY_CHECK(r.final_ints == original.final_ints);  // format 49

    // The content an importer depends on: the same for the round-tripped interface, and unaffected by where the
    // declarations sit or by the imports' fingerprints, but not by a change of the content itself.
    NATPY_CHECK_EQ(natpy::sema::interface_content_text(r), natpy::sema::interface_content_text(original));
    {
        ResolvedInterface moved = original;
        moved.fp_iface = 1;
        for (auto& [name, fn] : moved.functions) fn.span.line = 999;
        NATPY_CHECK_EQ(natpy::sema::interface_content_text(moved), natpy::sema::interface_content_text(original));
        moved.constexpr_final_var_text["LIMIT"] = "8";
        NATPY_CHECK(natpy::sema::interface_content_text(moved) != natpy::sema::interface_content_text(original));
    }
    NATPY_CHECK_EQ(r.classes.size(), 1);
    NATPY_CHECK_EQ(r.functions.size(), 2);
    NATPY_CHECK_EQ(r.decorators.size(), 1);
    NATPY_CHECK_EQ(r.variables.size(), 1);
    NATPY_CHECK_EQ(r.type_aliases.size(), 1);
    NATPY_CHECK_EQ(r.symbol_table.size(), 1);

    const ClassInterface& cls = r.classes.at("Point");
    NATPY_CHECK_EQ(cls.name, "Point");
    NATPY_CHECK_EQ(cls.is_final, true);
    NATPY_CHECK(cls.match_args == original.classes.at("Point").match_args && cls.match_args->size() == 2);  // format 47
    NATPY_CHECK_EQ(cls.field_defaults_nothrow, true);  // format 28
    NATPY_CHECK(cls.cpp_includes.size() == 1 && cls.cpp_includes[0].header == "extra.h");
    NATPY_CHECK(cls.emit_cpp.size() == 1 && cls.emit_cpp[0] == "// raw splice");
    NATPY_CHECK(cls.bases.size() == 1 && cls.bases[0].id.name == "object");
    NATPY_CHECK(cls.fields.size() == 1 && cls.fields[0].name == "x");
    NATPY_CHECK(resolved_type_eq(cls.fields[0].type, original.classes.at("Point").fields[0].type));
    NATPY_CHECK(cls.methods.size() == 1 && cls.methods[0].name == "sum");
    NATPY_CHECK(cls.methods[0].params.size() == 1 && cls.methods[0].params[0].name == "self");
    // default_expr is a raw AstNode* into the producer's own outline AST and
    // is never serialized (interface_io.h's header comment) -- always
    // nullptr after a round trip, regardless of the original value.
    NATPY_CHECK_EQ(cls.methods[0].params[0].default_expr, nullptr);
    NATPY_CHECK(cls.properties.size() == 1 && cls.properties[0].name == "double_x");
    NATPY_CHECK(cls.enum_members.size() == 1 && cls.enum_members[0].name == "ORIGIN");
    NATPY_CHECK(cls.enum_members[0].int_value.has_value() && *cls.enum_members[0].int_value == 0);
    NATPY_CHECK_EQ(cls.type_aliases.size(), 1);  // format 26
    NATPY_CHECK(resolved_type_eq(cls.type_aliases.at("AP"), original.classes.at("Point").type_aliases.at("AP")));

    const ResolvedFunction& fn = r.functions.at("distance");
    NATPY_CHECK_EQ(fn.is_static, true);
    NATPY_CHECK_EQ(fn.is_final, true);  // format 5
    NATPY_CHECK(fn.noexcept_spec == natpy::frontend::NoexceptSpec::Off);  // format 28
    NATPY_CHECK(fn.nothrow && fn.gen_body_nothrow && fn.defaults_nothrow && fn.noexcept_inferred);
    NATPY_CHECK_EQ(fn.is_noreturn, true);  // format 32
    NATPY_CHECK(resolved_type_eq(fn.return_type, original.functions.at("distance").return_type));
    NATPY_CHECK(fn.params.size() == 1 && fn.params[0].name == "p");
    NATPY_CHECK_EQ(fn.params[0].ownership, natpy::sema::ParamOwnership::Borrowed);  // format 4

    // Overload-expanded union parameters round-trip arm for arm, with `has_default` only on the arm that has it
    // (the default expression itself never crosses the boundary).
    const ResolvedFunction& pick = r.functions.at("pick");
    NATPY_CHECK(pick.is_union_expansion);
    NATPY_CHECK_EQ(pick.overloads.size(), 2);
    NATPY_CHECK(pick.overloads[0].is_overload && pick.overloads[0].overload_index == 0);
    NATPY_CHECK(pick.overloads[1].is_overload && pick.overloads[1].overload_index == 1);
    NATPY_CHECK(pick.overloads[0].params.size() == 1 && pick.overloads[1].params.size() == 1);
    NATPY_CHECK_EQ(pick.overloads[0].params[0].type.id.name, "int");
    NATPY_CHECK_EQ(pick.overloads[1].params[0].type.id.name, "str");
    NATPY_CHECK_EQ(pick.overloads[0].cpp_suffix, "");                    // format 33
    NATPY_CHECK_EQ(pick.overloads[1].cpp_suffix, "__natpy_overload_1");  // format 33
    NATPY_CHECK(!pick.overloads[0].params[0].has_default);
    NATPY_CHECK(pick.overloads[1].params[0].has_default);
    NATPY_CHECK_EQ(pick.overloads[0].params[0].default_expr, nullptr);
    NATPY_CHECK(pick.overloads[1].params[0].default_expr != nullptr);  // the default's AST is carried
    NATPY_CHECK(pick.params[0].has_default);

    const DecoratorSchema& decorator = r.decorators.at("trace");
    NATPY_CHECK_EQ(decorator.name, "trace");
    NATPY_CHECK_EQ(decorator.defining_module, "mypkg.decorators");
    NATPY_CHECK_EQ(decorator.origin_name, "trace");
    NATPY_CHECK_EQ(decorator.func_param, "func");
    NATPY_CHECK_EQ(decorator.wrapper_param, "wrapper");
    NATPY_CHECK_EQ(decorator.args_param, "args");
    NATPY_CHECK_EQ(decorator.kwargs_param, "kwargs");
    NATPY_CHECK_EQ(decorator.return_var, "R");
    NATPY_CHECK(decorator.is_factory);
    NATPY_CHECK(decorator.has_wraps);
    NATPY_CHECK_EQ(decorator.custom_args.size(), 2);
    NATPY_CHECK_EQ(decorator.custom_args[0].name, "label");
    NATPY_CHECK_EQ(decorator.custom_args[0].default_expr, nullptr);
    NATPY_CHECK_EQ(decorator.custom_args[1].name, "level");
    NATPY_CHECK(decorator.custom_args[1].default_expr != nullptr);
    NATPY_CHECK_EQ(decorator.custom_args[1].default_expr->kind(), "Constant");
    NATPY_CHECK(decorator.custom_args[1].default_expr->int_field("value").has_value());
    NATPY_CHECK_EQ(*decorator.custom_args[1].default_expr->int_field("value"), 2);
    NATPY_CHECK_EQ(decorator.read_metadata, std::set<std::string>({"__name__", "__module__"}));

    NATPY_CHECK(resolved_type_eq(r.variables.at("ORIGIN"), original.variables.at("ORIGIN")));
    NATPY_CHECK(resolved_type_eq(r.type_aliases.at("IntAlias"), original.type_aliases.at("IntAlias")));
    NATPY_CHECK_EQ(r.symbol_table.at("Point").module, "mypkg.shapes");
    NATPY_CHECK_EQ(r.symbol_table.at("Point").name, "Point");

    std::vector<std::string> wires{wire};
    // Every kind of constant a decorator argument can default to comes back as it was written, a small float included.
    {
        using natpy::frontend::AstNode;
        using natpy::frontend::AstValue;
        auto constant = [](AstValue value) {
            auto node = std::make_unique<AstNode>("Constant", natpy::diagnostics::SourceSpan{});
            node->set_field("value", std::move(value));
            return node;
        };
        std::vector<std::unique_ptr<AstNode>> defaults;
        defaults.push_back(constant(AstValue()));
        defaults.push_back(constant(AstValue(true)));
        defaults.push_back(constant(AstValue(1e-10)));
        defaults.push_back(constant(AstValue(std::string("a:b"))));
        defaults.push_back(constant(AstValue(AstValue::BytesTag{"\xff"})));
        auto negated = std::make_unique<AstNode>("UnaryOp", natpy::diagnostics::SourceSpan{});
        negated->set_field("op", AstValue(std::make_unique<AstNode>("USub", natpy::diagnostics::SourceSpan{})));
        negated->set_field("operand", AstValue(constant(AstValue(2.5))));
        defaults.push_back(std::move(negated));
        std::vector<AstValue> items;
        items.emplace_back(int64_t{7});
        items.emplace_back(constant(AstValue(int64_t{8})));
        auto tuple = std::make_unique<AstNode>("Tuple", natpy::diagnostics::SourceSpan{});
        tuple->set_field("elts", AstValue(std::move(items)));
        defaults.push_back(std::move(tuple));

        ResolvedInterface with_defaults = original;
        std::vector<DecoratorCustomArg>& args = with_defaults.decorators.at("trace").custom_args;
        args.clear();
        for (const auto& node : defaults) args.push_back(DecoratorCustomArg{"arg", nullptr, node.get()});
        // ... beside every optional part of a declaration.
        ClassInterface& full = with_defaults.classes.at("Point");
        full.fields[0].hash = true;
        full.fields[0].span.line = 3;
        full.properties[0].setter = 0;
        full.properties[0].deleter = 0;
        full.enum_members[0].str_value = "origin";
        natpy::sema::ResolvedTypeParam param;
        param.name = "T";
        param.bound_name = "object";
        param.bound = make_resolved_type("object", TypeCategory::Reference);
        param.default_value = make_resolved_type("int", TypeCategory::Value);
        param.constraints.push_back(*param.default_value);
        full.type_params.push_back(param);
        ResolvedParam& variadic = full.methods[0].params[0];
        variadic.variadic_element_type = param.bound;
        natpy::frontend::CppIncludeSpec include;
        include.header = "limits.h";
        include.undef_capture.push_back({"INT_MAX", "int"});
        with_defaults.cpp_includes.push_back(include);
        with_defaults.protocol_tests.push_back({param.bound->id, param.bound->id, {}});
        with_defaults.literal_final_values["N"] = {3, false};
        with_defaults.reexports["P"] = {"mypkg.other", "P", natpy::sema::ReexportOrigin::Kind::Class};
        natpy::sema::GenericAliasInfo alias;
        alias.type_param_names = {"T"};
        alias.value = defaults[0].get();
        alias.resolved = param.bound;
        with_defaults.generic_type_aliases["Alias"] = alias;

        const std::string full_wire = serialize_interface(with_defaults);
        std::optional<ResolvedInterface> read = deserialize_interface(full_wire, diagnostics);
        NATPY_REQUIRE(read.has_value());
        NATPY_CHECK_EQ(serialize_interface(*read), full_wire);
        wires.push_back(full_wire);
        const std::vector<DecoratorCustomArg>& got = read->decorators.at("trace").custom_args;
        NATPY_REQUIRE(got.size() == defaults.size());
        for (size_t k = 0; k < got.size(); ++k) {
            NATPY_REQUIRE(got[k].default_expr != nullptr);
            NATPY_CHECK_EQ(natpy::sema::ast_text(*got[k].default_expr), natpy::sema::ast_text(*defaults[k]));
        }
        NATPY_CHECK_EQ(got[2].default_expr->get("value")->as_double(), 1e-10);

        // A kind of value this format does not have: the tag after a constant's one field, `value`.
        std::string unknown_tag = full_wire;
        const size_t tag_at = unknown_tag.find("8:Constant1:15:value1:");
        NATPY_REQUIRE(tag_at != std::string::npos);
        unknown_tag[tag_at + std::string("8:Constant1:15:value1:").size()] = '9';
        std::vector<natpy::diagnostics::Diagnostic> reported;
        NATPY_CHECK(!deserialize_interface(unknown_tag, reported).has_value());
        NATPY_CHECK_EQ(reported.size(), 1);
    }

    // A truncated or corrupt .ntpi is a diagnostic, never a crash (untrusted bundle input -- library-bundles.md §5.3),
    // wherever it is cut, and also where a length or a count is no number or far beyond the data.
    std::vector<std::string> corrupt;
    for (const std::string& whole : wires) {
        for (size_t cut = 0; cut < whole.size(); ++cut) corrupt.push_back(whole.substr(0, cut));
    }
    const size_t name_at = wire.find("12:mypkg.shapes");
    NATPY_REQUIRE(name_at != std::string::npos);
    for (const char* length : {"x2", "/2", "999999", "18446744073709551615"}) {
        corrupt.push_back(wire.substr(0, name_at) + length + wire.substr(name_at + 2));
    }
    corrupt.push_back(wire.substr(0, name_at) + "12:mypkg.shapes18:999999999999999999");
    for (const std::string& data : corrupt) {
        std::vector<natpy::diagnostics::Diagnostic> reported;
        if (deserialize_interface(data, reported).has_value() || reported.size() != 1) {
            NATPY_CHECK_EQ(data, "(a corrupt interface that was accepted or not reported once)");
        }
    }

    return natpy::test::finish("interface_io_roundtrip_test");
}
