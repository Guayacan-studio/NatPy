#include "emit_runtime_owner.h"

#include "type_mapping.h"

namespace natpy::codegen {

namespace {

// natpy_translate_foreign (exceptions.md §7): a carrier's exception as it is, the close signal rethrown, and a C++
// library exception as the class natpy_classify_foreign names, constructed the way CPython raises it and chained to the
// exception being handled as a raise would be (natpy_raise).
std::string emit_translate_foreign(const std::string& builtins) {
    const std::string str = "NatPy::rt::natpy_make_ref<" + builtins + "::str>";
    auto with_args = [&](const std::string& cls) {
        return "NatPy::rt::natpy_make_ref<" + builtins + "::" + cls + ">(NatPy::rt::natpy_exception_args(" + str +
               "(__natpy_f.message)))";
    };
    std::string out;
    // The NatPy exception for what natpy_classify_foreign found.
    out += "namespace {\n";
    out += "NatPy::rt::Ref<NatPy::rt::Exception> natpy_foreign_exception(const NatPy::rt::detail::NatpyForeignError& "
           "__natpy_f) {\n";
    out += "    using NatPy::rt::detail::NatpyForeignClass;\n";
    out += "    NatPy::rt::NullableRef<" + builtins + "::str> __natpy_file;\n";
    out += "    if (__natpy_f.filename) __natpy_file = " + str + "(*__natpy_f.filename);\n";
    out += "    switch (__natpy_f.cls) {\n";
    out += "    case NatpyForeignClass::MemoryError:\n";
    out += "        return " + with_args("MemoryError") + ";\n";
    for (const char* cls : {"OSError", "FileNotFoundError", "FileExistsError", "PermissionError", "IsADirectoryError",
                            "NotADirectoryError"}) {
        out += "    case NatpyForeignClass::" + std::string(cls) + ":\n";
        out += "        return NatPy::rt::natpy_make_init<" + builtins + "::" + cls +
               ">(__natpy_f.error_number, " + str + "(__natpy_f.message), __natpy_file);\n";
    }
    out += "    case NatpyForeignClass::TimeoutError:\n";
    out += "        return NatPy::rt::natpy_make_init<" + builtins + "::TimeoutError>(" + str + "(__natpy_f.message));\n";
    out += "    case NatpyForeignClass::IndexError:\n";
    out += "        return NatPy::rt::natpy_make_ref<NatPy::rt::IndexError>(__natpy_f.message);\n";
    out += "    case NatpyForeignClass::NullPointerException:\n";
    out += "        return NatPy::rt::natpy_make_ref<NatPy::rt::NullPointerException>(__natpy_f.message);\n";
    out += "    case NatpyForeignClass::OverflowError:\n";
    out += "        return " + with_args("OverflowError") + ";\n";
    out += "    case NatpyForeignClass::ArithmeticError:\n";
    out += "        return " + with_args("ArithmeticError") + ";\n";
    out += "    case NatpyForeignClass::ValueError:\n";
    out += "        return NatPy::rt::natpy_make_ref<NatPy::rt::ValueError>(__natpy_f.message);\n";
    out += "    case NatpyForeignClass::TypeError:\n";
    out += "        return NatPy::rt::natpy_make_ref<NatPy::rt::TypeError>(__natpy_f.message);\n";
    out += "    case NatpyForeignClass::RuntimeError:\n";
    out += "    case NatpyForeignClass::Unknown:\n";
    out += "        break;\n";
    out += "    }\n";
    out += "    return " + with_args("RuntimeError") + ";\n";
    out += "}\n";
    out += "}  // namespace\n\n";
    out += "NatPy::rt::Ref<NatPy::rt::Exception> NatPy::rt::natpy_translate_foreign() {\n";
    out += "    try {\n";
    out += "        throw;\n";
    out += "    } catch (NatPy::rt::NatpyThrown& __natpy_thrown) {\n";
    out += "        return __natpy_thrown.exc;\n";
    out += "    } catch (const NatPy::rt::GeneratorExitSignal&) {\n";
    out += "        throw;\n";
    out += "    } catch (...) {\n";
    out += "    }\n";
    out += "    NatPy::rt::Ref<NatPy::rt::Exception> __natpy_made =\n";
    out += "        natpy_foreign_exception(NatPy::rt::detail::natpy_classify_foreign());\n";
    out += "    if (NatPy::rt::Exception* __natpy_handled = NatPy::rt::natpy_handled_exception()) {\n";
    out += "        NatPy::rt::natpy_chain_context(__natpy_made.operator->(), __natpy_handled);\n";
    out += "    }\n";
    out += "    return __natpy_made;\n";
    out += "}\n";
    return out;
}

}  // namespace

std::string emit_runtime_owner() {
    const std::string builtins = module_namespace("builtins");
    auto raise = [&](const std::string& cls, const std::string& message) {
        return "    NatPy::rt::natpy_raise(NatPy::rt::natpy_make_ref<" + builtins + "::" + cls +
               ">(NatPy::rt::natpy_exception_args(NatPy::rt::natpy_make_ref<" + builtins + "::str>(" + message +
               "))));\n";
    };
    std::string out;
    out += "\n#include \"natpy_rt/detail/state_impl.h\"\n";
    out += "#include \"natpy_rt/detail/foreign_impl.h\"\n\n";
    out += "[[noreturn]] void NatPy::rt::natpy_throw_zero_division(const char* __natpy_msg) {\n";
    out += raise("ZeroDivisionError", "std::string(__natpy_msg)");
    out += "}\n\n";
    out += "[[noreturn]] void NatPy::rt::natpy_throw_overflow_error(const std::string& __natpy_msg) {\n";
    out += raise("OverflowError", "__natpy_msg");
    out += "}\n\n";
    out += emit_translate_foreign(builtins);
    return out;
}

}  // namespace natpy::codegen
