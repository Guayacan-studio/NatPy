// class_cycles.h -- which classes' instances can be part of a reference cycle (docs/04-compiler-internals/
// class-cycles.md). Answers from the field types of every class the build knows; what it cannot see may close a cycle.
#pragma once

#include <string>
#include <vector>

#include "interface_lookup.h"

namespace natpy::analysis {

// What is known of the classes that derive from one nobody declared final.
enum class World {
    Program,  // every module of the program is here: its subclasses are these
    Library,  // a module compiled later may declare others
};

struct CycleVerdict {
    enum class Kind {
        Acyclic,
        Cyclic,
        ByArguments,  // a generic class: as its type arguments are
    };
    Kind kind = Kind::Acyclic;
    std::string why;  // of a cyclic one: the fields that lead back to it, or to something that may hold anything
};

// About an object whose class is exactly `id`. An object of a subclass has a verdict of its own.
CycleVerdict cycle_verdict(const Interfaces& interfaces, const sema::TypeId& id, World world);

// One line for each class of `modules` whose instances are objects, and one with the totals.
std::vector<std::string> report_class_cycles(const Interfaces& interfaces, const std::vector<std::string>& modules);

}  // namespace natpy::analysis
