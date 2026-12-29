#pragma once
// What `copy.deepcopy` and the `dataclasses` functions check and remember about the objects they rebuild
// (01-type-system/dataclasses.md §7, runtime/python/natpy_stdlib/copy.py).

#include <string>
#include <unordered_map>

#include "exceptions.h"

namespace NatPy {
namespace rt {

// `fn(x)` rebuilds `x` from the fields of its static class `C`, which would drop those a subclass adds.
template <typename C, typename P>
void natpy_require_exact(const P& x, const char* fn) {
    if (natpy_exact_is<C>(&*x)) [[likely]] return;
    natpy_throw_type_error(std::string(fn) + "() of a '" + natpy_type_name(&*x) + "' seen as a '" + C::natpy_qualname +
                           "': narrow it first (isinstance)");
}

// The copies one deepcopy() has made: an object reached twice, or from inside itself, is copied once. Each copy is held
// by the structure being built, so its address stays valid while the map is used.
class NatpyDeepcopyMemo {
public:
    // The copy of `source`, or None.
    template <typename T>
    NullableRef<T> find(const Ref<T>& source) const {
        const auto found = copies_.find(source.operator->());
        if (found == copies_.end()) return {};
        return NullableRef<T>(natpy_self_ref(static_cast<T*>(found->second)));
    }
    template <typename T>
    void add(const Ref<T>& source, const Ref<T>& copy) {
        copies_.emplace(source.operator->(), copy.operator->());
    }

private:
    std::unordered_map<const void*, void*> copies_;
};

}  // namespace rt
}  // namespace NatPy
