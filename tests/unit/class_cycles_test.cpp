// class_cycles_test.cpp -- unit tests of src/analysis/class_cycles.{h,cpp} (class-cycles.md): which classes can be part
// of a reference cycle, in a program whose classes are all here and in a library others may extend.
#include <string>
#include <utility>
#include <vector>

#include "../../src/analysis/class_cycles.h"
#include "test_check.h"

using natpy::analysis::cycle_verdict;
using natpy::analysis::CycleVerdict;
using natpy::analysis::Interfaces;
using natpy::analysis::World;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedBase;
using natpy::sema::ResolvedField;
using natpy::sema::ResolvedTypeParam;
using natpy::sema::TypeId;
using Kind = CycleVerdict::Kind;

namespace {

TypeId type(const std::string& name, std::vector<TypeId> args = {}) { return TypeId{"", name, std::move(args)}; }
TypeId param(const std::string& name) {
    TypeId id = type(name);
    id.is_type_param = true;
    return id;
}
TypeId own(const std::string& name, std::vector<TypeId> args = {}) { return TypeId{"m", name, std::move(args)}; }

// A module under construction.
struct Scene {
    Interfaces interfaces;

    ClassInterface& add(const std::string& name, std::vector<std::pair<std::string, TypeId>> fields = {},
                        std::vector<TypeId> bases = {}, std::vector<std::string> params = {}) {
        ClassInterface ci;
        ci.name = name;
        ci.id = own(name);
        for (auto& [field, id] : fields) {
            ResolvedField f;
            f.name = field;
            f.type.id = id;
            ci.fields.push_back(f);
        }
        for (TypeId& b : bases) ci.bases.push_back({std::move(b)});
        for (const std::string& p : params) {
            ResolvedTypeParam tp;
            tp.name = p;
            ci.type_params.push_back(tp);
        }
        return interfaces["m"].classes[name] = ci;
    }
    ClassInterface& add_final(const std::string& name, std::vector<std::pair<std::string, TypeId>> fields = {},
                              std::vector<TypeId> bases = {}, std::vector<std::string> params = {}) {
        ClassInterface& ci = add(name, std::move(fields), std::move(bases), std::move(params));
        ci.is_final = true;
        return ci;
    }
    Kind kind(const TypeId& id, World world = World::Program) const { return cycle_verdict(interfaces, id, world).kind; }
    std::string why(const TypeId& id, World world = World::Program) const {
        return cycle_verdict(interfaces, id, world).why;
    }
};

void test_fields() {
    Scene s;
    s.add("Leaf", {{"n", type("int")}, {"s", type("str")}, {"p", TypeId{"cython", "pointer", {}}}});
    s.add("Tree", {{"left", own("Tree")}});
    s.add("Kids", {{"kids", type("list", {type("tuple", {type("int"), own("Kids")})})}});
    s.add("Names", {{"names", type("dict", {type("str"), type("list", {own("Leaf")})})}});
    s.add("Native", {{"v", TypeId{"cython", "vector", {own("Native")}}}});
    s.add("A", {{"b", own("B")}});
    s.add("B", {{"a", own("A")}});
    s.add("User", {{"a", own("A")}});  // holds a cycle and is in none
    NATPY_CHECK(s.kind(own("Leaf")) == Kind::Acyclic);
    NATPY_CHECK_EQ(s.why(own("Tree")), std::string("left: Tree"));
    NATPY_CHECK_EQ(s.why(own("Kids")), std::string("kids: list / item: tuple / item: Kids"));
    NATPY_CHECK(s.kind(own("Names")) == Kind::Acyclic);
    NATPY_CHECK(s.kind(own("Native")) == Kind::Cyclic);
    NATPY_CHECK_EQ(s.why(own("B")), std::string("a: A / b: B"));
    NATPY_CHECK(s.kind(own("User")) == Kind::Acyclic);
}

void test_what_holds_anything() {
    Scene s;
    s.add("Any", {{"x", type("object")}});
    s.add("Calls", {{"f", type("Callable", {type("int")})}});
    s.add("Unknown", {{"f", TypeId{"elsewhere", "Thing", {}}}});
    s.add("Failure", {}, {type("Exception")});
    s.add("Plain", {}, {type("object")});
    s.add("Native").emit_cpp = {"std::vector<Box> v;"};
    s.add("Raw").emit_cpp = {"Window* window = nullptr;"};
    s.add("Steps", {{"g", type("int")}}).fields[0].type.is_generator = true;
    s.add("Deep", {{"xs", type("list", {own("Any")})}});
    NATPY_CHECK_EQ(s.why(own("Any")), std::string("x: object"));
    NATPY_CHECK_EQ(s.why(own("Calls")), std::string("f: Callable"));
    s.interfaces["collections.abc"].classes["Callable"] = s.interfaces["m"].classes["Plain"];
    s.add("Abstract", {{"f", TypeId{"collections.abc", "Callable", {}}}});
    NATPY_CHECK_EQ(s.why(own("Abstract")), std::string("f: Callable"));
    NATPY_CHECK_EQ(s.why(own("Unknown")), std::string("f: Thing"));
    NATPY_CHECK_EQ(s.why(own("Failure")), std::string("base Exception"));
    NATPY_CHECK(s.kind(own("Plain")) == Kind::Acyclic);
    NATPY_CHECK_EQ(s.why(own("Native")), std::string("hand-written C++ of Native"));
    NATPY_CHECK(s.kind(own("Raw")) == Kind::Acyclic);
    NATPY_CHECK_EQ(s.why(own("Steps")), std::string("g: a suspended generator"));
    NATPY_CHECK_EQ(s.why(own("Deep")), std::string("xs: list / item: Any / x: object"));
}

// A slot holds the subclasses of its type: those here, and in a library those nobody has written yet.
void test_subclasses() {
    Scene s;
    s.add("Part");
    s.add("Owner", {{"part", own("Part")}});
    NATPY_CHECK(s.kind(own("Owner")) == Kind::Acyclic);
    NATPY_CHECK_EQ(s.why(own("Owner"), World::Library), std::string("part: Part, open to subclasses"));
    NATPY_CHECK(s.kind(own("Part"), World::Library) == Kind::Acyclic);

    s.add("Middle", {}, {own("Part")});
    s.interfaces["other"];  // the subclass may be anywhere in the program
    s.add("Back", {{"owner", own("Owner")}}, {own("Middle")});
    NATPY_CHECK_EQ(s.why(own("Owner")), std::string("part: Part (Back) / owner: Owner"));
    NATPY_CHECK(s.kind(own("Part")) == Kind::Acyclic);  // an object that is a Part and no more
    NATPY_CHECK(s.kind(own("Back")) == Kind::Cyclic);

    // What a base declares, its subclasses hold.
    s.add("Linked", {{"next", own("Sub")}});
    s.add("Sub", {}, {own("Linked")});
    NATPY_CHECK(s.kind(own("Sub")) == Kind::Cyclic);

    Scene f;
    f.add_final("Part");
    f.add("Owner", {{"part", own("Part")}, {"kind", own("Color")}, {"at", own("Point")}});
    f.add("Color").enum_kind = natpy::sema::EnumKind::Plain;
    f.add("Point", {{"x", type("float")}}).is_value_type = true;
    NATPY_CHECK(f.kind(own("Owner"), World::Library) == Kind::Acyclic);
}

void test_interfaces() {
    Scene s;
    s.add("Shape").is_interface = true;
    s.add("Round", {}, {own("Shape")}).is_interface = true;
    s.add("Circle", {{"r", type("float")}}, {own("Round")});
    s.add("Scene", {{"shapes", type("list", {own("Shape")})}});
    NATPY_CHECK(s.kind(own("Scene")) == Kind::Acyclic);
    NATPY_CHECK(s.kind(own("Scene"), World::Library) == Kind::Cyclic);
    s.add("Group", {{"scene", own("Scene")}}, {own("Shape")});
    NATPY_CHECK_EQ(s.why(own("Scene")), std::string("shapes: list / item: Shape (Group) / scene: Scene"));

    ClassInterface& sized = s.add("Sized");
    sized.is_interface = sized.is_protocol = true;
    s.add("Bag", {{"x", own("Sized")}});
    NATPY_CHECK(s.kind(own("Bag")) == Kind::Cyclic);
    s.add("Source", {}, {}, {"T"}).is_interface = true;
    s.add("Reader", {{"from_", own("Source", {type("int")})}});
    NATPY_CHECK(s.kind(own("Reader")) == Kind::Cyclic);
}

void test_generics() {
    Scene s;
    s.add_final("Box", {{"item", param("T")}}, {}, {"T"});
    s.add("Link", {{"next", own("Link", {param("T")})}, {"item", param("T")}}, {}, {"T"});
    s.add("Leaf");
    s.add("Self", {{"box", own("Box", {own("Self")})}});
    s.add("Ints", {{"box", own("Box", {type("int")})}});
    NATPY_CHECK(s.kind(own("Box", {param("T")})) == Kind::ByArguments);
    NATPY_CHECK(s.kind(own("Box", {own("Leaf")})) == Kind::Acyclic);
    NATPY_CHECK(s.kind(own("Box", {own("Self")})) == Kind::Cyclic);
    NATPY_CHECK(s.kind(own("Link", {param("T")})) == Kind::Cyclic);
    NATPY_CHECK_EQ(s.why(own("Self")), std::string("box: Box / item: Self"));
    NATPY_CHECK(s.kind(own("Ints")) == Kind::Acyclic);

    // Subclasses of a generic class, where the slot's arguments are theirs, and where they are not.
    s.add("Slot", {}, {}, {"T"});
    s.add("User", {{"slot", own("Slot", {own("User")})}});
    s.add("Other", {{"slot", own("Slot", {type("int")})}});
    s.add("Pair", {}, {}, {"A", "B"});
    s.add("Same", {{"pair", own("Pair", {own("Same"), type("int")})}});
    NATPY_CHECK(s.kind(own("User")) == Kind::Acyclic);
    s.add("Keeping", {{"kept", param("U")}}, {own("Slot", {param("U")})}, {"U"});
    NATPY_CHECK_EQ(s.why(own("User")), std::string("slot: Slot (Keeping) / kept: User"));
    NATPY_CHECK(s.kind(own("Other")) == Kind::Acyclic);
    s.add("Strings", {{"other", own("Other")}}, {own("Slot", {type("str")})});
    NATPY_CHECK(s.kind(own("Other")) == Kind::Acyclic);
    s.add("Twice", {{"u", param("U")}}, {own("Pair", {param("U"), param("U")})}, {"U"});
    NATPY_CHECK(s.kind(own("Same")) == Kind::Acyclic);  // no Twice is a Pair of two types
    // A class asked about with its own parameter answers for every argument, `str` included.
    s.add("Any", {{"slot", own("Slot", {param("T")})}}, {}, {"T"});
    s.add("Both", {{"pair", own("Pair", {param("T"), type("int")})}}, {}, {"T"});
    NATPY_CHECK(s.kind(own("Any", {type("int")})) == Kind::Acyclic);
    s.add("Named", {{"any", own("Any", {type("str")})}}, {own("Slot", {type("str")})});
    NATPY_CHECK(s.kind(own("Any", {param("T")})) == Kind::ByArguments);
    NATPY_CHECK(s.kind(own("Any", {type("str")})) == Kind::Cyclic);
    NATPY_CHECK(s.kind(own("Both", {param("T")})) == Kind::ByArguments);
    Scene o;
    o.add("Slot", {}, {}, {"T"});
    o.add("Any", {{"slot", own("Slot", {param("T")})}}, {}, {"T"});
    o.add("Named", {{"any", own("Any", {type("str")})}}, {own("Slot", {type("str")})});
    NATPY_CHECK(o.kind(own("Any", {param("T")})) == Kind::ByArguments);
    NATPY_CHECK(o.kind(own("Any", {type("str")})) == Kind::Cyclic);
    NATPY_CHECK(o.kind(own("Any", {type("int")})) == Kind::Acyclic);

    // A class of another module that shares the name is another class.
    ClassInterface namesake = s.interfaces["m"].classes["Leaf"];
    namesake.name = "Holder";
    namesake.id = TypeId{"other", "Holder", {}};
    s.interfaces["other"].classes["Holder"] = namesake;
    s.add("Holder", {{"h", namesake.id}}, {}, {"T"});
    NATPY_CHECK(s.kind(own("Holder", {param("T")})) == Kind::Acyclic);

    // A base that names its parameter twice is a slot's class where both arguments are, or may be, one type.
    Scene t;
    t.add("Pair", {}, {}, {"A", "B"});
    t.add("Twice", {{"u", param("U")}}, {own("Pair", {param("U"), param("U")})}, {"U"});
    t.add("Ints", {{"pair", own("Pair", {type("int"), type("int")})}});
    t.add("Selves", {{"pair", own("Pair", {own("Selves"), own("Selves")})}});
    t.add("Late", {{"pair", own("Pair", {own("Late", {param("T")}), param("T")})}}, {}, {"T"});
    t.add("Early", {{"pair", own("Pair", {own("Root"), param("T")})}}, {}, {"T"});
    t.add("Root", {{"early", own("Early", {own("Root")})}});
    NATPY_CHECK(t.kind(own("Ints")) == Kind::Acyclic);
    NATPY_CHECK_EQ(t.why(own("Selves")), std::string("pair: Pair (Twice) / u: Selves"));
    NATPY_CHECK_EQ(t.why(own("Late", {param("T")})), std::string("pair: Pair (Twice) / u: Late"));
    NATPY_CHECK(t.kind(own("Early", {param("T")})) == Kind::ByArguments);

    // Tuples of different lengths are different types.
    Scene u;
    u.add("Slot", {}, {}, {"T"});
    u.add("Short", {{"user", own("User")}}, {own("Slot", {type("tuple", {type("int")})})});
    u.add("User", {{"slot", own("Slot", {type("tuple", {type("int"), type("int")})})}});
    NATPY_CHECK(u.kind(own("User")) == Kind::Acyclic);

    s.add("More", {{"extra", param("V")}}, {own("Slot", {param("U")})}, {"U", "V"});
    NATPY_CHECK_EQ(s.why(own("Other")), std::string("slot: Slot (More of any type)"));

    Scene g;
    g.add("Slot", {}, {}, {"T"});
    g.add("Grows", {{"next", own("Slot", {type("list", {param("U")})})}}, {own("Slot", {param("U")})}, {"U"});
    g.add("User", {{"slot", own("Slot", {type("int")})}});
    NATPY_CHECK_EQ(g.why(own("User")), std::string("too many types to follow"));
}

void test_report() {
    Scene s;
    s.add("Leaf");
    s.add("Tree", {{"left", own("Tree")}});
    s.add("Owner", {{"leaf", own("Leaf")}});
    s.add_final("Box", {{"item", param("T")}}, {}, {"T"});
    s.add("Shape").is_interface = true;
    s.add("Point").is_value_type = true;
    const std::vector<std::string> lines = natpy::analysis::report_class_cycles(s.interfaces, {"m"});
    const std::vector<std::string> expected = {
        "m.Box: as its type arguments",
        "m.Leaf: acyclic",
        "m.Owner: acyclic in this program only (leaf: Leaf, open to subclasses)",
        "m.Tree: cyclic (left: Tree)",
        "4 class(es): 2 acyclic, 1 as their type arguments, 1 cyclic; in any program that uses them: "
        "1 acyclic, 1 as their type arguments, 2 cyclic",
    };
    NATPY_CHECK(lines == expected);
    for (const std::string& line : lines) std::printf("%s\n", line.c_str());
}

}  // namespace

int main() {
    test_fields();
    test_what_holds_anything();
    test_subclasses();
    test_interfaces();
    test_generics();
    test_report();
    return natpy::test::finish("class_cycles_test");
}
