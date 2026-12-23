// override_binding.h -- how a call made with a base method's signature binds the parameters of the method overriding it
// (docs/01-type-system/classes-inheritance.md §5d). S4 rejects an override it cannot bind; S6 emits, for one whose C++
// signature differs, a virtual forwarder that passes the arguments on this way.
#pragma once

#include "interface.h"

namespace natpy::sema {

struct OverrideBinding {
    // What the override's own parameter receives.
    enum class Source {
        Argument,  // the base's parameter `base_index`
        Default,   // its own default: the base has no such parameter
        Collect,   // `*args`: the base's positional parameters `collected`, then the base's own `*args`
        Empty,     // `**kwargs` over a base without one
    };
    struct Param {
        Source source = Source::Default;
        size_t base_index = 0;
    };
    std::vector<Param> params;  // one per parameter of the override
    std::vector<size_t> collected;
    std::optional<size_t> base_vararg;
    // Why some call the base accepts would fail in the override, for "'C.m' overrides 'B.m' ..."; empty when none does.
    std::string problem;
};

OverrideBinding bind_override(const std::vector<ResolvedParam>& base, const std::vector<ResolvedParam>& own);

}  // namespace natpy::sema
