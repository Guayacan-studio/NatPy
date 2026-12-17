// vcxproj_test.cpp -- unit tests of src/backend/vcxproj.{h,cpp}: how the MSVC requests natpy builds map onto MSBuild
// properties, the recorded configuration's round trip, and the rendered project, filters and solution
// (docs/04-compiler-internals/visual-studio.md). Runs on every host: writing a project spawns no compiler.

#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "../../src/backend/vcxproj.h"
#include "test_check.h"

namespace vs = natpy::backend::vs;
using natpy::backend::CxxInvokeRequest;
using natpy::backend::EmitKind;
using natpy::backend::SourceLanguage;

namespace {

bool contains(const std::string& text, const std::string& part) { return text.find(part) != std::string::npos; }

std::size_t count(const std::string& text, const std::string& part) {
    std::size_t n = 0;
    for (std::size_t pos = text.find(part); pos != std::string::npos; pos = text.find(part, pos + 1)) ++n;
    return n;
}

std::string read(const std::filesystem::path& path) {
    std::ifstream in(path, std::ios::binary);
    std::stringstream text;
    text << in.rdbuf();
    return text.str();
}

// The compile request the driver builds for an emitted module of an Xbox-recipe build.
CxxInvokeRequest xbox_compile() {
    CxxInvokeRequest req;
    req.emit_kind = EmitKind::Object;
    req.optimize = "3";
    req.debug = true;
    req.flto = true;
    req.section_gc = true;
    req.include_dirs = {"C:/natpy/runtime/include", "C:/game/out"};
    req.cxxflags = {"/wd4996", "/arch:AVX2", "/d2vzeroupper", "-D_GAMING_XBOX=1",  "/D", "WINAPI_FAMILY=WINAPI_FAMILY_GAMES",
                    "/I",      "C:/gdk/include", "/fsanitize=address", "/favor:AMD64"};
    req.msvc_pch_header = "natpy_pch_gc.h";
    req.source_files = {"C:/game/out/pkg/__init__.cpp"};
    return req;
}

vs::Configuration sample(const std::string& name, const std::string& out) {
    CxxInvokeRequest base = xbox_compile();
    base.optimize = "0";
    base.flto = false;
    base.cxxflags = {"-DNATPY_RT_NO_GC", "/bigobj;x"};
    vs::Configuration c;
    c.name = name;
    c.output = out + "/game.exe";
    c.int_dir = out + "/__msbuild__/" + name + "/";
    c.generated_root = out;
    c.pch_header = base.msvc_pch_header;
    c.base = vs::classify_compile(base);
    vs::Unit pch{out + "/natpy_pch_gc.h.cpp", "natpy_pch.obj", c.base, true};
    vs::Unit module{out + "/pkg/__init__.cpp", "pkg/__init__.obj", c.base, false};
    vs::Unit root{out + "/app/__init__.cpp", "app/__init__.obj", c.base, false};
    CxxInvokeRequest c_req = base;
    c_req.language = SourceLanguage::C;
    c_req.cxxflags = {"/W4"};
    vs::Unit helper{"C:/game/native/helper.c", "__natpy_extra__/0_helper.obj", vs::classify_compile(c_req), false};
    c.units = {pch, module, root, helper};
    c.link.debug = true;
    c.link.dependencies = {"C:/natpy/stdlib/natpy_stdlib.lib", "kernel32.lib"};
    c.headers = {out + "/pkg/__init__.h"};
    c.python_sources = {{"C:/game/src/pkg/__init__.py", "pkg/__init__.py"}, {"C:/game/src/app.py", "app.py"}};
    c.debug_dir = "C:/game";
    c.debug_args = "--level 1";
    c.debug_env = {"GAME_DATA=C:/game/data"};
    c.regen_argv = {"C:/natpy/bin/natpy.exe", "@C:/game/vs/natpy/" + name + ".rsp"};
    c.regen_dir = "C:/game";
    return c;
}

}  // namespace

int main() {
    // ---- compile flags: properties where MSBuild has one, the rest in order in AdditionalOptions ----
    {
        const vs::ClSettings cl = vs::classify_compile(xbox_compile());
        NATPY_CHECK_EQ(cl.optimize, "3");
        NATPY_CHECK(cl.debug && cl.flto && cl.section_gc && cl.asan && !cl.c_language);
        NATPY_CHECK_EQ(cl.pch_header, "natpy_pch_gc.h");
        NATPY_CHECK_EQ(cl.defines.size(), std::size_t{2});
        NATPY_CHECK_EQ(cl.defines[0], "_GAMING_XBOX=1");
        NATPY_CHECK_EQ(cl.defines[1], "WINAPI_FAMILY=WINAPI_FAMILY_GAMES");
        NATPY_CHECK_EQ(cl.include_dirs.size(), std::size_t{3});
        NATPY_CHECK_EQ(cl.include_dirs[2], "C:/gdk/include");
        NATPY_CHECK_EQ(cl.disabled_warnings.size(), std::size_t{1});
        NATPY_CHECK_EQ(cl.disabled_warnings[0], "4996");
        NATPY_CHECK_EQ(cl.enhanced_instruction_set, "AdvancedVectorExtensions2");
        NATPY_CHECK_EQ(cl.options.size(), std::size_t{4});
        NATPY_CHECK_EQ(cl.options[0], "/bigobj");   // build_msvc_argv's own, without a property
        NATPY_CHECK_EQ(cl.options[1], "/Zc:__cplusplus");
        NATPY_CHECK_EQ(cl.options[2], "/d2vzeroupper");
        NATPY_CHECK_EQ(cl.options[3], "/favor:AMD64");

        // A C translation unit never uses the C++ precompiled header.
        CxxInvokeRequest c_req = xbox_compile();
        c_req.language = SourceLanguage::C;
        const vs::ClSettings c = vs::classify_compile(c_req);
        NATPY_CHECK(c.c_language && c.pch_header.empty());
        NATPY_CHECK(c.options.size() == 3 && c.options[0] == "/bigobj" && c.options[1] == "/d2vzeroupper");
    }

    // ---- link flags: the Xbox recipe's ldflags and export-ldflags ----
    {
        CxxInvokeRequest link;
        link.emit_kind = EmitKind::Binary;
        link.optimize = "2";
        link.section_gc = true;
        link.source_files = {"C:/out/a.o", "C:/out/b.o", "C:/libs/native.lib", "C:/libs/extra.obj"};
        link.ldflags = {"C:/stdlib/lib/xbox-series/gc/natpy_stdlib.lib",
                        "/NODEFAULTLIB:kernel32",
                        "/NODEFAULTLIB",
                        "/LIBPATH:C:/gxdk/Lib/amd64",
                        "xgameplatform.lib",
                        "/SUBSYSTEM:WINDOWS",
                        "/ENTRY:mainCRTStartup",
                        "/d2:-vzeroupper",
                        "/SUBSYSTEM:CONSOLE,6.0",
                        "/DEFAULTLIB:foo.lib",
                        "/Users/me/libnatpy_stdlib.a"};
        const vs::LinkSettings l = vs::classify_link(link, {"C:/out/a.o", "C:/out/b.o"});
        NATPY_CHECK(l.opt_ref && l.opt_icf && !l.debug && !l.flto);
        NATPY_CHECK_EQ(l.dependencies.size(), std::size_t{5});
        NATPY_CHECK_EQ(l.dependencies[0], "C:/libs/native.lib");
        NATPY_CHECK_EQ(l.dependencies[2], "C:/stdlib/lib/xbox-series/gc/natpy_stdlib.lib");
        NATPY_CHECK_EQ(l.dependencies[3], "xgameplatform.lib");
        NATPY_CHECK_EQ(l.dependencies[4], "/Users/me/libnatpy_stdlib.a");   // a POSIX path is a file, not a flag
        NATPY_CHECK_EQ(l.ignored_libraries.size(), std::size_t{1});
        NATPY_CHECK_EQ(l.ignored_libraries[0], "kernel32");
        NATPY_CHECK(l.ignore_all_default_libraries);
        NATPY_CHECK_EQ(l.library_dirs.size(), std::size_t{1});
        NATPY_CHECK_EQ(l.subsystem, "Windows");
        NATPY_CHECK_EQ(l.entry, "mainCRTStartup");
        NATPY_CHECK_EQ(l.options.size(), std::size_t{3});   // /d2:..., the versioned /SUBSYSTEM, /DEFAULTLIB:foo.lib
        NATPY_CHECK_EQ(l.options[1], "/SUBSYSTEM:CONSOLE,6.0");

        // A debug link keeps the references but never folds identical code.
        link.debug = true;
        const vs::LinkSettings d = vs::classify_link(link, {});
        NATPY_CHECK(d.opt_ref && !d.opt_icf);
        link.optimize = "0";
        const vs::LinkSettings o0 = vs::classify_link(link, {});
        NATPY_CHECK(!o0.opt_ref && !o0.opt_icf);
    }

    // ---- platform, toolset, debug-information format ----
    {
        NATPY_CHECK_EQ(vs::platform_for_target("xbox-series"), "Gaming.Xbox.Scarlett.x64");
        NATPY_CHECK_EQ(vs::platform_for_target("xbox-one"), "Gaming.Xbox.XboxOne.x64");
        NATPY_CHECK_EQ(vs::platform_for_target("xbox-series-msvc"), "Gaming.Xbox.Scarlett.x64");
        NATPY_CHECK_EQ(vs::platform_for_target("xbox-one-msvc"), "Gaming.Xbox.XboxOne.x64");
        NATPY_CHECK_EQ(vs::platform_for_target("windows-gdk-x64"), "Gaming.Desktop.x64");
        NATPY_CHECK_EQ(vs::platform_for_target("windows-x86_64-msvc"), "x64");
        NATPY_CHECK_EQ(vs::toolset_for_version("2022", nullptr), "v143");
        NATPY_CHECK_EQ(vs::toolset_for_version("2026", nullptr), "v145");

        vs::Configuration c = sample("debug", "C:/game/out");
        NATPY_CHECK(vs::edit_and_continue(c));
        c.platform = "Gaming.Xbox.Scarlett.x64";
        NATPY_CHECK(!vs::edit_and_continue(c));
        c.platform = "x64";
        c.base.flto = true;
        NATPY_CHECK(!vs::edit_and_continue(c));
    }

    // ---- clang-cl: a variant's GNU-style flags in a ClangCL project ----
    {
        CxxInvokeRequest compile = xbox_compile();
        compile.cxxflags = {"-Wno-deprecated-declarations", "-march=znver2", "-DGAME=1", "-I", "C:/gdk/include",
                            "-fsanitize=address", "/favor:AMD64"};
        const vs::ClSettings cl = vs::classify_compile(compile, /*clang_cl=*/true);
        NATPY_CHECK(cl.asan && cl.flto);
        NATPY_CHECK_EQ(cl.defines.size(), std::size_t{1});
        NATPY_CHECK_EQ(cl.include_dirs.back(), "C:/gdk/include");
        // Each Clang-driver flag through /clang:, a cl-style one as it is, and Clang's LTO (WholeProgramOptimization is
        // ignored by the ClangCL toolset).
        NATPY_CHECK((cl.options == std::vector<std::string>{"/bigobj", "/Zc:__cplusplus", "/clang:-Wno-all",
                                                             "/clang:-Wno-deprecated-declarations",
                                                             "/clang:-march=znver2", "/favor:AMD64", "-flto=thin"}));

        CxxInvokeRequest link;
        link.emit_kind = EmitKind::Binary;
        link.optimize = "s";
        link.section_gc = true;
        link.ldflags = {"-Wl,/SUBSYSTEM:WINDOWS,/ENTRY:mainCRTStartup", "-Wl,/NODEFAULTLIB:kernel32", "-LC:/gxdk/Lib/amd64",
                        "-L", "C:/gxdk/Lib/amd64/Scarlett", "-lxgameplatform", "-Xlinker", "/d2:-vzeroupper",
                        "-fuse-ld=lld", "-flto=thin", "-fsanitize=address", "-shared"};
        const vs::LinkSettings l = vs::classify_link(link, {}, /*clang_cl=*/true);
        NATPY_CHECK_EQ(l.subsystem, "Windows");
        NATPY_CHECK_EQ(l.entry, "mainCRTStartup");
        NATPY_CHECK((l.ignored_libraries == std::vector<std::string>{"kernel32"}));
        NATPY_CHECK((l.library_dirs == std::vector<std::string>{"C:/gxdk/Lib/amd64", "C:/gxdk/Lib/amd64/Scarlett"}));
        NATPY_CHECK((l.dependencies == std::vector<std::string>{"xgameplatform.lib"}));
        NATPY_CHECK((l.options == std::vector<std::string>{"/d2:-vzeroupper"}));

        NATPY_CHECK_EQ(vs::platform_for_target("windows-gdk-x64-clang"), "Gaming.Desktop.x64");
        NATPY_CHECK_EQ(vs::platform_for_target("windows-x86_64-clangcl"), "x64");

        // clang-cl has no /ZI, and lld-link takes the bitcode objects of an LTO build without /LTCG.
        vs::Configuration c = sample("clang", "C:/game/out");
        c.toolset = vs::kClangClToolset;
        NATPY_CHECK(!vs::edit_and_continue(c));
        c.link.flto = true;
        const std::string text = vs::render_vcxproj("game", {c}, nullptr);
        NATPY_CHECK(contains(text, "<PlatformToolset>ClangCL</PlatformToolset>"));
        NATPY_CHECK(contains(text, "<LinkTimeCodeGeneration>Default</LinkTimeCodeGeneration>"));
        NATPY_CHECK(!contains(text, "EditAndContinue"));
    }

    // ---- the recorded configuration round-trips ----
    {
        const vs::Configuration c = sample("debug", "C:/game/out");
        const std::optional<vs::Configuration> back = vs::from_json(vs::to_json(c));
        NATPY_REQUIRE(back.has_value());
        NATPY_CHECK(*back == c);
        NATPY_CHECK(!vs::from_json("{\"version\": 0}").has_value());
        NATPY_CHECK(!vs::from_json("not json").has_value());
    }

    // ---- the rendered project ----
    {
        const vs::Configuration debug = sample("debug", "C:/game/build/debug/out");
        vs::Configuration xbox = sample("xbox-series", "C:/game/build/xbox/out");
        xbox.platform = "Gaming.Xbox.Scarlett.x64";
        xbox.gdk_edition = "260403";
        xbox.game_config = "C:/game/MicrosoftGame.config";
        xbox.base.optimize = "3";
        xbox.base.flto = true;
        xbox.link.subsystem = "Windows";
        xbox.link.ignored_libraries = {"kernel32"};
        std::string stamp;
        const std::string text = vs::render_vcxproj("game", {debug, xbox}, &stamp);
        NATPY_CHECK_EQ(stamp.size(), std::size_t{16});
        NATPY_CHECK(contains(text, "<NatPyProjectStamp>" + stamp + "</NatPyProjectStamp>"));
        std::string again;
        NATPY_CHECK_EQ(vs::render_vcxproj("game", {debug, xbox}, &again), text);   // deterministic, GUIDs too
        NATPY_CHECK_EQ(again, stamp);

        NATPY_CHECK(contains(text, "<ProjectConfiguration Include=\"debug|x64\">"));
        NATPY_CHECK(contains(text, "<ProjectConfiguration Include=\"xbox-series|Gaming.Xbox.Scarlett.x64\">"));
        NATPY_CHECK(contains(text, "<XdkEditionTarget>260403</XdkEditionTarget>"));
        NATPY_CHECK(contains(text, "<MGCCompile Include=\"C:\\game\\MicrosoftGame.config\" />"));
        // The stdlib archives are built with /MD, whatever MSBuild's Debug default.
        NATPY_CHECK_EQ(count(text, "<RuntimeLibrary>MultiThreadedDLL</RuntimeLibrary>"), std::size_t{2});
        NATPY_CHECK(contains(text, "<DebugInformationFormat>EditAndContinue</DebugInformationFormat>"));
        NATPY_CHECK(contains(text, "<DebugInformationFormat>ProgramDatabase</DebugInformationFormat>"));
        NATPY_CHECK(contains(text, "<RemoveUnreferencedCodeData>true</RemoveUnreferencedCodeData>"));   // /Zc:inline
        NATPY_CHECK(contains(text, "<SubSystem>Windows</SubSystem>"));
        NATPY_CHECK(contains(text, "<IgnoreSpecificDefaultLibraries>kernel32</IgnoreSpecificDefaultLibraries>"));
        // No inherited %(AdditionalDependencies): MSBuild's kernel32/user32 set would break a /NODEFAULTLIB link.
        NATPY_CHECK(!contains(text, "%(AdditionalDependencies)"));
        NATPY_CHECK(contains(text, "<AdditionalDependencies>C:\\natpy\\stdlib\\natpy_stdlib.lib;kernel32.lib</AdditionalDependencies>"));
        // One object per module path: two `__init__` modules never share an object.
        NATPY_CHECK(contains(text, "<ObjectFileName>$(IntDir)pkg\\__init__.obj</ObjectFileName>"));
        NATPY_CHECK(contains(text, "<ObjectFileName>$(IntDir)app\\__init__.obj</ObjectFileName>"));
        NATPY_CHECK(contains(text, "<PrecompiledHeader>Create</PrecompiledHeader>"));
        NATPY_CHECK(contains(text, "<ForcedIncludeFiles>natpy_pch_gc.h</ForcedIncludeFiles>"));
        // The C source: its own language settings and flags, no PCH.
        NATPY_CHECK(contains(text, "<CompileAs>CompileAsC</CompileAs>"));
        NATPY_CHECK(contains(text, "<PrecompiledHeader>NotUsing</PrecompiledHeader>"));
        NATPY_CHECK(contains(text, "<AdditionalOptions>/bigobj /W4</AdditionalOptions>"));
        // MSBuild's own syntax characters reach the tools escaped.
        NATPY_CHECK(contains(text, "/bigobj%3Bx"));
        NATPY_CHECK(contains(text, "%40C:/game/vs/natpy/debug.rsp"));
        // The debugger: only the local platforms.
        NATPY_CHECK_EQ(count(text, "<DebuggerFlavor>WindowsLocalDebugger</DebuggerFlavor>"), std::size_t{1});
        NATPY_CHECK(contains(text, "<LocalDebuggerCommandArguments>--level 1</LocalDebuggerCommandArguments>"));
        // Python sources once, whatever the number of configurations.
        NATPY_CHECK_EQ(count(text, "<None Include=\"C:\\game\\src\\app.py\" />"), std::size_t{1});
        NATPY_CHECK(contains(text, "<Target Name=\"NatPyRegenerate\" BeforeTargets=\"PrepareForBuild\""));

        const std::string filters = vs::render_filters({debug, xbox});
        NATPY_CHECK(contains(filters, "<Filter Include=\"Generated C++\\debug\\pkg\">"));
        NATPY_CHECK(contains(filters, "<Filter Include=\"Native Sources\\xbox-series\">"));
        NATPY_CHECK(contains(filters, "<Filter Include=\"Python\\pkg\">"));

        const std::string sln = vs::render_solution("game", {debug, xbox});
        NATPY_CHECK(contains(sln, "Format Version 12.00"));
        NATPY_CHECK(contains(sln, "\"game\", \"game.vcxproj\""));
        NATPY_CHECK(contains(sln, ".xbox-series|Gaming.Xbox.Scarlett.x64.Build.0 = xbox-series|Gaming.Xbox.Scarlett.x64"));
    }

    // ---- the project directory: configurations accumulate, a full generation prunes the stale ones ----
    {
        const std::filesystem::path dir = std::filesystem::temp_directory_path() / "natpy_vcxproj_test";
        std::filesystem::remove_all(dir);
        NATPY_CHECK_EQ(vs::write_project(dir.string(), "game", sample("debug", "C:/game/d")), "");
        NATPY_CHECK_EQ(vs::write_project(dir.string(), "game", sample("release", "C:/game/r")), "");
        std::string project = read(dir / "game.vcxproj");
        NATPY_CHECK(contains(project, "Include=\"debug|x64\"") && contains(project, "Include=\"release|x64\""));
        NATPY_CHECK(std::filesystem::exists(dir / "game.vcxproj.filters"));
        NATPY_CHECK(std::filesystem::exists(dir / "game.sln"));
        const std::string stamp = read(dir / "natpy" / "project.stamp");
        NATPY_CHECK(contains(project, "<NatPyProjectStamp>" + stamp.substr(0, 16) + "</NatPyProjectStamp>"));

        NATPY_CHECK_EQ(vs::render_project_dir(dir.string(), "game", {"release"}), "");
        project = read(dir / "game.vcxproj");
        NATPY_CHECK(!contains(project, "Include=\"debug|x64\"") && contains(project, "Include=\"release|x64\""));
        NATPY_CHECK(!std::filesystem::exists(dir / "natpy" / "debug.json"));
        NATPY_CHECK(!vs::render_project_dir((dir / "missing").string(), "game", {}).empty());
        std::filesystem::remove_all(dir);
    }

    return natpy::test::finish("vcxproj_test");
}
