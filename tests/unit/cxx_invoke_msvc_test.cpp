// cxx_invoke_msvc_test.cpp -- asserts that toolchain resolution classifies
// native MSVC (cl.exe) correctly without spawning it, per the "add MSVC as
// a second Windows toolchain" plan's Phase 1
// (docs/04-compiler-internals/project-layout.md's Windows-toolchain
// section). detect_compiler_type()'s MSVC basename check
// (src/backend/cxx_invoke.cpp) is not guarded by any platform #ifdef, so
// this is meaningfully testable on every host, not just Windows.
//
// detect_compiler_type() itself lives in cxx_invoke.cpp's anonymous
// namespace (not exported via the header), so this test drives it
// indirectly through the public resolve_toolchain() API's --cxx
// user-supplied-path branch, which calls detect_compiler_type() on
// whatever path is given -- mirroring how a real `--cxx <path>` invocation
// would resolve. A real (even if empty) file must exist at the given path
// for resolve_toolchain()'s existence check to pass and reach the basename
// classification at all, so this test creates throwaway temp files rather
// than asserting against nonexistent synthetic paths.
//
// Not wired into tests/harness/run_tests.py (that harness drives whole
// `natpy` invocations over .py fixtures, per testing.md; this is a plain
// C++ unit test of one src/ translation unit) -- registered directly as its
// own SCons-built/run executable instead (see builder/scons_main.py's
// test_cpp step), mirroring natpy_interface_io_roundtrip_test's precedent.

#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <random>
#include <string>
#include <vector>

#include "../../src/backend/cxx_invoke.h"
#include "test_check.h"

namespace fs = std::filesystem;
using natpy::backend::build_cxx_argv;
using natpy::backend::CompilerType;
using natpy::backend::CxxInvokeRequest;
using natpy::backend::CxxInvokeResult;
using natpy::backend::EmitKind;
using natpy::backend::invoke_backend;
using natpy::backend::ResolvedToolchain;
using natpy::backend::resolve_toolchain;
using natpy::backend::SourceLanguage;

namespace {

// Creates an empty throwaway file at `dir/name` and returns its path.
fs::path make_stub_file(const fs::path& dir, const std::string& name) {
    fs::path p = dir / name;
    std::ofstream(p.string()) << "";
    return p;
}

bool contains(const std::vector<std::string>& argv, const std::string& token) {
    for (const std::string& t : argv) {
        if (t == token) return true;
    }
    return false;
}

// The argv on one line, tokens separated by " | ", for exact comparisons that show the difference on a failure.
std::string join(const std::vector<std::string>& tokens) {
    std::string out;
    for (std::size_t i = 0; i < tokens.size(); ++i) {
        if (i > 0) out += " | ";
        out += tokens[i];
    }
    return out;
}

ResolvedToolchain make_msvc_rt() {
    ResolvedToolchain rt;
    rt.cxx_path = "cl.exe";
    rt.found = true;
    rt.compiler_type = CompilerType::MSVC;
    rt.how = "test";
    return rt;
}

}  // namespace

int main() {
    // A directory of its own per run: the mingw and MSVC test legs can run at the same time on one machine.
    fs::path tmp_dir =
        fs::temp_directory_path() / ("natpy_cxx_invoke_msvc_test_" + std::to_string(std::random_device{}()));
    std::error_code ec;
    fs::remove_all(tmp_dir, ec);
    fs::create_directories(tmp_dir, ec);
    NATPY_REQUIRE(!ec);

    // "cl.exe" (exact basename match) -> MSVC, no spawn required.
    {
        fs::path cl_exe = make_stub_file(tmp_dir, "cl.exe");
        CxxInvokeRequest req;
        req.cxx = cl_exe.string();
        ResolvedToolchain rt = resolve_toolchain(req);
        NATPY_CHECK(rt.found);
        NATPY_CHECK_EQ(rt.compiler_type, CompilerType::MSVC);
        NATPY_CHECK_EQ(rt.how, "user-supplied");
        // A user-supplied cl.exe is never wrapped in ccache either (see
        // resolve_toolchain()'s user-supplied branch), whether or not a
        // ccache happens to be on PATH.
        NATPY_CHECK(rt.cache_wrapper.empty());
    }

    // "cl" (bare, no .exe suffix) -> MSVC too, same exact-basename rule.
    {
        fs::path cl_bare = make_stub_file(tmp_dir, "cl");
        CxxInvokeRequest req;
        req.cxx = cl_bare.string();
        ResolvedToolchain rt = resolve_toolchain(req);
        NATPY_CHECK(rt.found);
        NATPY_CHECK_EQ(rt.compiler_type, CompilerType::MSVC);
    }

    // Case-insensitive: "CL.EXE" also matches (Windows filenames are
    // case-insensitive; the check must not require lowercase on disk).
    {
        fs::path cl_upper = make_stub_file(tmp_dir, "CL.EXE");
        CxxInvokeRequest req;
        req.cxx = cl_upper.string();
        ResolvedToolchain rt = resolve_toolchain(req);
        NATPY_CHECK(rt.found);
        NATPY_CHECK_EQ(rt.compiler_type, CompilerType::MSVC);
    }

    // A generic "cl"-containing name must NOT match -- the check is an
    // exact basename match, not a substring match (the plan's own stated
    // rationale: "cl" is a short, generic name that could otherwise
    // misfire on unrelated tools).
    {
        fs::path decoy = make_stub_file(tmp_dir, "clang-tool.exe");
        CxxInvokeRequest req;
        req.cxx = decoy.string();
        ResolvedToolchain rt = resolve_toolchain(req);
        NATPY_CHECK(rt.found);
        NATPY_CHECK(rt.compiler_type != CompilerType::MSVC);
    }
    {
        fs::path decoy = make_stub_file(tmp_dir, "clang++");
        CxxInvokeRequest req;
        req.cxx = decoy.string();
        ResolvedToolchain rt = resolve_toolchain(req);
        NATPY_CHECK(rt.found);
        // A stub (non-executable) file named "clang++" fails the
        // --version spawn and is classified Unknown, not MSVC -- the
        // MSVC-specific assertion under test is simply that it is never
        // misclassified as MSVC.
        NATPY_CHECK(rt.compiler_type != CompilerType::MSVC);
    }

    // Objective-C and Objective-C++ need a Clang or GCC toolchain: invoke_backend refuses them for cl.exe before it
    // builds an argv or spawns anything (the stub cl.exe is an empty file, so a spawn attempt would fail differently).
    for (SourceLanguage language : {SourceLanguage::ObjC, SourceLanguage::ObjCxx}) {
        CxxInvokeRequest req;
        req.cxx = (tmp_dir / "cl.exe").string();
        req.emit_kind = EmitKind::Object;
        req.language = language;
        req.source_files = {language == SourceLanguage::ObjC ? "glue.m" : "glue.mm"};
        req.output = "glue.obj";
        CxxInvokeResult result = invoke_backend(req);
        NATPY_CHECK(!result.ok);
        NATPY_CHECK_EQ(result.error_message, "Objective-C sources need a Clang or GCC toolchain");
        NATPY_CHECK(result.combined_output.empty());
        NATPY_CHECK_EQ(result.cxx_path, (tmp_dir / "cl.exe").string());
    }

    fs::remove_all(tmp_dir, ec);

    // ---- build_cxx_argv() MSVC argv-shape assertions (Phase 2) ----
    ResolvedToolchain msvc_rt = make_msvc_rt();

    // Object (compile-only): /std:, /O<n>, /MD, /I, /c, /Fo<output>, no
    // leading-dash GNU flags anywhere.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Object;
        req.std_version = "c++20";
        req.optimize = "2";
        req.debug = true;
        req.include_dirs = {"/runtime/include"};
        req.quote_include_dirs = {"/out"};
        req.source_files = {"mod.cpp"};
        req.output = "mod.o";
        std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
        NATPY_CHECK(contains(argv, "/std:c++20"));
        NATPY_CHECK(contains(argv, "/O2"));
        NATPY_CHECK(contains(argv, "/Z7"));
        NATPY_CHECK(contains(argv, "/MD"));
        NATPY_CHECK(contains(argv, "/I/runtime/include"));
        NATPY_CHECK(contains(argv, "/c"));
        NATPY_CHECK(contains(argv, "/Fomod.o"));
        NATPY_CHECK(contains(argv, "mod.cpp"));
        NATPY_CHECK(!contains(argv, "-c"));          // never the GNU spelling
        NATPY_CHECK(!contains(argv, "-o"));
        NATPY_CHECK(!contains(argv, "-iquote/out")); // no -iquote for MSVC

        // quote_include_dirs ("/out") must NEVER become an /I entry for
        // MSVC: real-hardware verification found MSVC's /I searches both
        // quote- and angle-form includes for every file in the TU,
        // regardless of argv order, so adding it lets a generated
        // `string.h` module shadow the *system* <string.h> and breaks
        // MSVC's own STL headers -- see build_msvc_argv's own top comment.
        NATPY_CHECK(!contains(argv, "/I/out"));
    }

    // Binary link: /Fe<output>, /link /DEBUG /LTCG when debug+flto requested.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Binary;
        req.debug = true;
        req.flto = true;
        req.source_files = {"mod.o", "main.o"};
        req.output = "a.exe";
        req.ldflags = {"/EXTRAFLAG"};
        std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
        NATPY_CHECK(contains(argv, "/Fea.exe"));
        NATPY_CHECK(contains(argv, "/GL"));   // whole-program opt (compile-side of /LTCG)
        NATPY_CHECK(contains(argv, "/link"));
        NATPY_CHECK(contains(argv, "/DEBUG"));
        NATPY_CHECK(contains(argv, "/LTCG"));
        NATPY_CHECK(contains(argv, "/EXTRAFLAG"));
        // /link and its flags must come after both object files.
        auto it_link = std::find(argv.begin(), argv.end(), "/link");
        auto it_obj = std::find(argv.begin(), argv.end(), "main.o");
        NATPY_CHECK(it_link != argv.end() && it_obj != argv.end());
        NATPY_CHECK(it_obj < it_link);
    }

    // Section GC at the link: /OPT:REF always, /OPT:ICF unless the link is a debug or sanitizer one, before the
    // user's flags so /OPT:NOREF in --ldflags still wins; /OPT:NOREF /OPT:NOICF at -O0 and with the opt-out (link.exe
    // would run both passes by default), nothing for a PCH/object step.
    {
        const auto link = [](const char* optimize, bool debug) {
            CxxInvokeRequest req;
            req.emit_kind = EmitKind::Binary;
            req.optimize = optimize;
            req.debug = debug;
            req.source_files = {"a.obj"};
            req.output = "a.exe";
            req.ldflags = {"/OPT:NOREF"};
            return req;
        };
        NATPY_CHECK_EQ(join(build_cxx_argv(link("s", false), msvc_rt)),
                       "cl.exe | /nologo | /EHsc | /permissive- | /bigobj | /std:c++20 | /Zc:__cplusplus | /Zc:inline | /O1 | /Os | "
                       "/MD | a.obj | /Fea.exe | /link | /OPT:REF | /OPT:ICF | /STACK:8388608 | /OPT:NOREF");
        // -g: the references stay, the folding goes.
        const std::vector<std::string> debug = build_cxx_argv(link("2", true), msvc_rt);
        NATPY_CHECK(contains(debug, "/OPT:REF") && !contains(debug, "/OPT:ICF"));
        // A sanitizer anywhere on the command line drops the folding too.
        CxxInvokeRequest sanitized = link("2", false);
        sanitized.cxxflags = {"/fsanitize=address"};
        const std::vector<std::string> asan = build_cxx_argv(sanitized, msvc_rt);
        NATPY_CHECK(contains(asan, "/OPT:REF") && !contains(asan, "/OPT:ICF"));
        const std::vector<std::string> o0 = build_cxx_argv(link("0", false), msvc_rt);
        NATPY_CHECK(!contains(o0, "/OPT:REF") && contains(o0, "/OPT:NOREF") && contains(o0, "/OPT:NOICF"));
        CxxInvokeRequest off = link("3", false);
        off.section_gc = false;
        const std::vector<std::string> opted_out = build_cxx_argv(off, msvc_rt);
        NATPY_CHECK(!contains(opted_out, "/OPT:REF") && contains(opted_out, "/OPT:NOICF"));
        CxxInvokeRequest shared = link("3", false);
        shared.emit_kind = EmitKind::Shared;
        NATPY_CHECK(contains(build_cxx_argv(shared, msvc_rt), "/OPT:ICF"));
    }

    // Shared library: /LD present.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Shared;
        req.source_files = {"mod.o"};
        req.output = "mod.dll";
        std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
        NATPY_CHECK(contains(argv, "/LD"));
        NATPY_CHECK(contains(argv, "/Femod.dll"));
        NATPY_CHECK(!contains(argv, "-shared"));
    }

    // PCH creation: /Yc"<header>" + /Fp<pch path>, wrapper .cpp as source.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Pch;
        req.msvc_pch_header = "natpy_pch_gc.h";
        req.msvc_pch_path = "natpy_pch_gc.h.pch";
        req.source_files = {"natpy_pch_gc.h.cpp"};  // wrapper .cpp, not the header itself
        std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
        NATPY_CHECK(contains(argv, "/Ycnatpy_pch_gc.h"));
        NATPY_CHECK(contains(argv, "/Fpnatpy_pch_gc.h.pch"));
        NATPY_CHECK(contains(argv, "natpy_pch_gc.h.cpp"));
        NATPY_CHECK(!contains(argv, "-x"));  // never the Clang/GCC "-x c++-header" spelling
    }

    // PCH consumption: every compiling TU that participates in an MSVC PCH
    // gets /Yu + /Fp + /FI, distinct from the creating TU's /Yc.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Object;
        req.msvc_pch_header = "natpy_pch_gc.h";
        req.msvc_pch_path = "natpy_pch_gc.h.pch";
        req.source_files = {"mod.cpp"};
        req.output = "mod.o";
        std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
        NATPY_CHECK(contains(argv, "/Yunatpy_pch_gc.h"));
        NATPY_CHECK(contains(argv, "/Fpnatpy_pch_gc.h.pch"));
        NATPY_CHECK(contains(argv, "/FInatpy_pch_gc.h"));
        NATPY_CHECK(!contains(argv, "/Ycnatpy_pch_gc.h"));  // /Yc only on the creating TU
        NATPY_CHECK(!contains(argv, "-include"));  // never the Clang/GCC "-include" spelling
    }

    // The PCH and every object that uses it take the same codegen flags: cl.exe warns C4653 about a /Yu compile whose
    // optimization differs from the /Yc one, and then compiles the unit unoptimized. The /Yu compile turns both
    // that and C4605 into errors.
    {
        for (const char* level : {"0", "1", "2", "3", "s", "z"}) {
            CxxInvokeRequest object;
            object.emit_kind = EmitKind::Object;
            object.optimize = level;
            object.msvc_pch_header = "natpy_pch_gc.h";
            object.msvc_pch_path = "natpy_pch_gc.h.pch";
            object.source_files = {"mod.cpp"};
            object.output = "mod.o";
            CxxInvokeRequest pch = object;
            pch.emit_kind = EmitKind::Pch;
            pch.source_files = {"natpy_pch_gc.h.cpp"};
            pch.output = "natpy_pch_gc.h.obj";
            const std::vector<std::string> object_argv = build_cxx_argv(object, msvc_rt);
            const std::vector<std::string> pch_argv = build_cxx_argv(pch, msvc_rt);
            for (const char* flag : {"/O1", "/O2", "/Od", "/Os", "/Gy", "/Gw"}) {
                NATPY_CHECK_EQ(contains(pch_argv, flag), contains(object_argv, flag));
            }
            NATPY_CHECK(contains(pch_argv, std::string(level) == "0" ? "/Od" : (std::string(level) == "2" || std::string(level) == "3") ? "/O2" : "/O1"));
            NATPY_CHECK(contains(object_argv, "/we4653") && contains(object_argv, "/we4605"));
            NATPY_CHECK(!contains(pch_argv, "/we4653"));
        }
        CxxInvokeRequest pch;
        pch.emit_kind = EmitKind::Pch;
        pch.optimize = "s";
        pch.section_gc = false;
        pch.msvc_pch_header = "natpy_pch_gc.h";
        pch.msvc_pch_path = "natpy_pch_gc.h.pch";
        pch.source_files = {"natpy_pch_gc.h.cpp"};
        pch.output = "natpy_pch_gc.h.obj";
        const std::vector<std::string> argv = build_cxx_argv(pch, msvc_rt);
        NATPY_CHECK(contains(argv, "/O1") && contains(argv, "/Os") && !contains(argv, "/Gy"));
        // The same request as an object compile (--no-section-gc): neither has /Gy /Gw.
        CxxInvokeRequest object = pch;
        object.emit_kind = EmitKind::Object;
        object.source_files = {"mod.cpp"};
        object.output = "mod.obj";
        NATPY_CHECK(!contains(build_cxx_argv(object, msvc_rt), "/Gy") && !contains(build_cxx_argv(object, msvc_rt), "/Gw"));
        // -frtti never reaches a NatPy TU or the PCH (runtime-type-info.md section 8); an extra native source keeps it.
        pch.section_gc = true;
        pch.rtti = true;
        NATPY_CHECK(contains(build_cxx_argv(pch, msvc_rt), "/GR-"));
        object.rtti = true;
        NATPY_CHECK(contains(build_cxx_argv(object, msvc_rt), "/GR-"));
        object.native_source = true;
        NATPY_CHECK(contains(build_cxx_argv(object, msvc_rt), "/GR") && !contains(build_cxx_argv(object, msvc_rt), "/GR-"));
    }

    // No cache wrapper is ever prepended for MSVC (resolve_toolchain()
    // never populates one for cl.exe -- neither of ccache's modes works
    // with natpy's `#line` output, see the user-supplied branch there).
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Object;
        req.source_files = {"mod.cpp"};
        ResolvedToolchain rt = make_msvc_rt();
        rt.cache_wrapper = "ccache";  // simulate what resolve_toolchain() would
                                      // have set if it hadn't been cleared for MSVC
        std::vector<std::string> argv = build_cxx_argv(req, rt);
        // build_cxx_argv() only *honors* rt.cache_wrapper if non-empty --
        // the actual "never populate it for MSVC" guarantee lives in
        // resolve_toolchain(), already asserted indirectly by this file's
        // resolve_toolchain() tests above never observing a wrapper. This
        // assertion instead documents build_cxx_argv()'s own contract: IF
        // given a wrapper, it still prepends it (the MSVC branch does not
        // special-case cache_wrapper away a second time).
        NATPY_CHECK(contains(argv, "ccache"));
    }

    // C++ translation units keep every option they always had, in the same order.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Object;
        req.optimize = "2";
        req.debug = true;
        req.include_dirs = {"/inc"};
        req.cxxflags = {"/DNAME=1"};
        req.source_files = {"mod.cpp"};
        req.output = "mod.obj";
        NATPY_CHECK_EQ(join(build_cxx_argv(req, msvc_rt)),
                       "cl.exe | /nologo | /EHsc | /GR- | /permissive- | /bigobj | /std:c++20 | /Zc:__cplusplus | /Zc:inline | /O2 | /Gy | /Gw | /Z7 | "
                       "/MD | /I/inc | /DNAME=1 | mod.cpp | /c | /Fomod.obj");

        // Section GC: /Gy /Gw from -O1 up (size levels included), none at -O0 or with the opt-out.
        for (const char* level : {"1", "s", "z", "3"}) {
            req.optimize = level;
            const std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
            NATPY_CHECK(contains(argv, "/Gy") && contains(argv, "/Gw"));
        }
        req.optimize = "0";
        NATPY_CHECK(!contains(build_cxx_argv(req, msvc_rt), "/Gy"));
        req.optimize = "2";
        req.section_gc = false;
        NATPY_CHECK(!contains(build_cxx_argv(req, msvc_rt), "/Gw"));
        req.section_gc = true;

        // Size optimization: /O1 with an explicit /Os, for both `s` and `z`; the speed levels stay one switch.
        for (const char* level : {"s", "z"}) {
            req.optimize = level;
            const std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
            const auto o1 = std::find(argv.begin(), argv.end(), "/O1");
            NATPY_REQUIRE(o1 != argv.end() && o1 + 1 != argv.end());
            NATPY_CHECK_EQ(*(o1 + 1), "/Os");
        }
        req.optimize = "3";
        NATPY_CHECK(contains(build_cxx_argv(req, msvc_rt), "/O2"));
        NATPY_CHECK(!contains(build_cxx_argv(req, msvc_rt), "/Os"));
    }

    // C translation units: /TC, the language-neutral options, none of the C++-only ones, and no precompiled header.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Object;
        req.language = SourceLanguage::C;
        req.optimize = "2";
        req.debug = true;
        req.flto = true;
        req.include_dirs = {"/inc"};
        req.cxxflags = {"/DNAME=1"};
        req.msvc_pch_header = "natpy_pch_gc.h";
        req.msvc_pch_path = "natpy_pch_gc.h.pch";
        req.source_files = {"glue.c"};
        req.output = "glue.obj";
        std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
        NATPY_CHECK_EQ(join(argv), "cl.exe | /nologo | /TC | /bigobj | /O2 | /Gy | /Gw | /Z7 | /GL | /MD | /I/inc | /DNAME=1 | "
                                   "glue.c | /c | /Foglue.obj");
        for (const char* cxx_only : {"/std:c++20", "/Zc:__cplusplus", "/Zc:inline", "/EHsc", "/permissive-"}) {
            NATPY_CHECK(!contains(argv, cxx_only));
        }
        for (const char* pch : {"/Yunatpy_pch_gc.h", "/Fpnatpy_pch_gc.h.pch", "/FInatpy_pch_gc.h"}) {
            NATPY_CHECK(!contains(argv, pch));
        }
        // /TC applies to the sources that follow it on the command line.
        auto it_tc = std::find(argv.begin(), argv.end(), "/TC");
        auto it_source = std::find(argv.begin(), argv.end(), "glue.c");
        NATPY_CHECK(it_tc < it_source);
    }

    // The language describes the sources of one Object compile; a link request is C++ whatever the field says.
    {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Binary;
        req.language = SourceLanguage::C;
        req.source_files = {"mod.obj"};
        req.output = "a.exe";
        std::vector<std::string> argv = build_cxx_argv(req, msvc_rt);
        NATPY_CHECK(contains(argv, "/EHsc"));
        NATPY_CHECK(contains(argv, "/std:c++20"));
        NATPY_CHECK(!contains(argv, "/TC"));
    }

    // Objective-C has no cl.exe front end: no argv at all.
    for (SourceLanguage language : {SourceLanguage::ObjC, SourceLanguage::ObjCxx}) {
        CxxInvokeRequest req;
        req.emit_kind = EmitKind::Object;
        req.language = language;
        req.source_files = {"glue.m"};
        req.output = "glue.obj";
        NATPY_CHECK(build_cxx_argv(req, msvc_rt).empty());
    }

    // The ELF ThinLTO cache option follows the linker a `-###` listing names (resolve_toolchain's probe).
    {
        const std::string gnu =
            "clang version 19.1.7\nTarget: aarch64-unknown-linux-gnu\n"
            " \"/usr/lib/llvm-19/bin/clang\" \"-cc1\" \"-flto=thin\"\n"
            " \"/usr/bin/ld\" \"-plugin\" \"/usr/lib/llvm-19/lib/LLVMgold.so\" \"-o\" \"/dev/null\"\n";
        NATPY_CHECK_EQ(natpy::backend::linker_in_driver_listing(gnu), std::string("/usr/bin/ld"));
        const std::string lld = " \"/usr/bin/clang\" \"-cc1\"\n \"/usr/bin/ld.lld\" \"-o\" \"a\"";
        NATPY_CHECK_EQ(natpy::backend::linker_in_driver_listing(lld), std::string("/usr/bin/ld.lld"));
        NATPY_CHECK_EQ(natpy::backend::linker_in_driver_listing("clang: error: no input files\n"), std::string());
        NATPY_CHECK_EQ(natpy::backend::elf_lto_cache_flag(true, "c"), std::string("-Wl,--thinlto-cache-dir=c"));
        NATPY_CHECK_EQ(natpy::backend::elf_lto_cache_flag(false, "c"), std::string("-Wl,-plugin-opt,cache-dir=c"));
    }

    return natpy::test::finish("cxx_invoke_msvc_test");
}
