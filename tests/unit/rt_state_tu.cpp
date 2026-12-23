// The runtime's process-wide state for test executables that link no `builtins`
// (docs/04-compiler-internals/shared-libraries.md I1). Without the stdlib layer the throwers raise the runtime's own
// ValueError.
#include <string>

#include "natpy_rt/detail/state_impl.h"

[[noreturn]] void NatPy::rt::natpy_throw_zero_division(const char* msg) {
    NatPy::rt::natpy_throw_value_error(msg);
}

[[noreturn]] void NatPy::rt::natpy_throw_overflow_error(const std::string& msg) {
    NatPy::rt::natpy_format_value_error(msg);
}

// Without the stdlib's classes a foreign exception has no NatPy class to become: tests that need the translation link
// a `builtins` owner.
NatPy::rt::Ref<NatPy::rt::Exception> NatPy::rt::natpy_translate_foreign() {
    try {
        throw;
    } catch (NatPy::rt::NatpyThrown& thrown) {
        return thrown.exc;
    } catch (...) {
        return NatPy::rt::natpy_make_ref<NatPy::rt::Exception>("unknown C++ exception");
    }
}
