#define PROBE_BUILDING_core
#include "core.h"

#include <mutex>
#include <unordered_map>
#include <vector>

#include "natpy_rt/detail/foreign_impl.h"

namespace probe {

void* intern(uint64_t key, void* (*make)()) {
    static std::mutex lock;
    static std::unordered_map<uint64_t, void*> objects;
    const std::lock_guard<std::mutex> guard(lock);
    auto [it, inserted] = objects.try_emplace(key, nullptr);
    if (inserted) it->second = make();
    return it->second;
}

Exception* translate_foreign() {
    try {
        throw;
    } catch (Thrown& thrown) {
        return thrown.exc;
    } catch (...) {
    }
    const NatPy::rt::detail::NatpyForeignError f = NatPy::rt::detail::natpy_classify_foreign();
    return new Translated(static_cast<int>(f.cls), f.message, f.error_number.value_or(-1), f.filename.value_or(""));
}

int core_vector_reserve_past_max() {
    std::vector<char> v;
    volatile std::size_t size = v.max_size() + 1;
    v.reserve(size);
    return static_cast<int>(v.capacity() > 0);
}

char core_string_at(std::size_t i) { return std::string("core").at(i); }

}  // namespace probe
