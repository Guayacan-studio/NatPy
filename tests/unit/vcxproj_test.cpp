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

std::string unused_stamp;

// The flags of a compile, and the settings they become.
vs::ClSettings compile_settings(std::vector<std::string> flags, bool clang_cl = false) {
    CxxInvokeRequest req;
    req.cxxflags = std::move(flags);
    return vs::classify_compile(req, clang_cl);
}

vs::LinkSettings link_settings(std::vector<std::string> flags, bool clang_cl = false) {
    CxxInvokeRequest req;
    req.emit_kind = EmitKind::Binary;
    req.ldflags = std::move(flags);
    return vs::classify_link(req, {}, clang_cl);
}

void test_flag_spellings() {
    using Names = std::vector<std::string>;
    // One-letter options take the rest of their token, or the next one, or nothing at the end.
    vs::ClSettings cl = compile_settings({"-DA=1", "/D", "B", "-Iinc", "/I", "dir", "", "-wd4100", "plain", "/D"});
    NATPY_CHECK((cl.defines == Names{"A=1", "B", ""} && cl.include_dirs == Names{"inc", "dir"}));
    NATPY_CHECK(cl.disabled_warnings == Names{"4100"} && cl.options.back() == "plain");
    const std::pair<const char*, const char*> sets[] = {{"SSE", "StreamingSIMDExtensions"},
                                                        {"sse2", "StreamingSIMDExtensions2"},
                                                        {"AVX512", "AdvancedVectorExtensions512"},
                                                        {"IA32", "NoExtensions"}};
    for (const auto& [arch, value] : sets) {
        NATPY_CHECK_EQ(compile_settings({std::string("/arch:") + arch}).enhanced_instruction_set, value);
    }
    NATPY_CHECK_EQ(compile_settings({"/arch:ARMv8"}).options.back(), "/arch:ARMv8");
    NATPY_CHECK(compile_settings({"-fsanitize=address"}, true).asan);
    NATPY_CHECK_EQ(compile_settings({"-Wextra"}, true).options.back(), "/clang:-Wextra");
    NATPY_CHECK_EQ(compile_settings({"/W4"}, true).options.back(), "/W4");

    vs::LinkSettings link = link_settings({"-libpath:a", "/NODEFAULTLIB:b.lib", "-nodefaultlib", "/SUBSYSTEM:windows",
                                           "-ENTRY:start", "x.OBJ", "y.o", "z.a", "k.lib", "/abs/dir/lib.lib", "", "@rsp",
                                           "/OPT:REF", "-verbose"});
    NATPY_CHECK(link.library_dirs == Names{"a"} && link.ignored_libraries == Names{"b.lib"});
    NATPY_CHECK(link.ignore_all_default_libraries && link.subsystem == "Windows" && link.entry == "start");
    NATPY_CHECK((link.dependencies == Names{"x.OBJ", "y.o", "z.a", "k.lib", "/abs/dir/lib.lib"}));
    NATPY_CHECK((link.options == Names{"@rsp", "/OPT:REF", "-verbose"}));
    NATPY_CHECK_EQ(link_settings({"/SUBSYSTEM:CONSOLE,6.0"}).options.size(), 1U);
    NATPY_CHECK_EQ(link_settings({"/SUBSYSTEM:NATIVE"}).subsystem, "Native");

    // A clang-cl variant's flags are its driver's: what they mean to lld-link is kept, the rest is dropped.
    link = link_settings({"-Wl,/MAP,/OPT:REF", "-Xlinker", "/DEBUG", "-L", "d", "-Le", "-LIBPATH:f", "-lz", "-fuse-ld=lld",
                          "-flto=thin", "-fsanitize=address", "--target=x", "-fms-runtime-lib=dll", "-march=x86-64-v3",
                          "-shared", "-g", "-L"}, true);
    NATPY_CHECK((link.library_dirs == Names{"d", "e", "f"} && link.dependencies == Names{"z.lib"}));
    NATPY_CHECK((link.options == Names{"/MAP", "/OPT:REF", "/DEBUG"}));
    NATPY_CHECK(link_settings({"-Xlinker"}, true).options.empty());

    CxxInvokeRequest req;
    req.optimize = "2";
    req.emit_kind = EmitKind::Shared;
    NATPY_CHECK(vs::classify_link(req, {}).opt_ref && vs::classify_link(req, {}).opt_icf);
    req.cxxflags = {"/fsanitize=address"};
    NATPY_CHECK(!vs::classify_link(req, {}).opt_icf);
    req.emit_kind = EmitKind::Static;
    NATPY_CHECK(!vs::classify_link(req, {}).opt_ref);
}

// Everything a configuration may carry, and what each part becomes in the project file.
void test_every_setting() {
    vs::Configuration c = sample("a%$@;'&<>\"", "C:/game/out");
    c.debug_args = "--x \"y\"";
    c.include_path = {"C:/inc;x"};
    c.library_path = {"C:/lib"};
    c.executable_path = {"C:/bin"};
    c.game_config = "C:/MicrosoftGame.config";
    c.gdk_edition = "250400";
    c.link.ignore_all_default_libraries = true;
    c.link.subsystem = "Console";
    c.link.entry = "start";
    c.link.opt_ref = c.link.opt_icf = true;
    c.link.flto = true;
    c.regen_argv = {"C:/a b/natpy.exe", "", "@x.rsp"};
    c.base.asan = true;
    std::string text = vs::render_vcxproj("game", {c}, unused_stamp);
    for (const char* part :
         {"a%25%24%40%3B%27&amp;&lt;&gt;&quot;", "<IncludePath>C:\\inc%3Bx;$(IncludePath)", "<LibraryPath>C:\\lib;",
          "<ExecutablePath>C:\\bin;", "<IgnoreAllDefaultLibraries>true", "<SubSystem>Console", "<EntryPointSymbol>start",
          "<EnableCOMDATFolding>true", "UseLinkTimeCodeGeneration", "&quot;C:/a b/natpy.exe&quot; &quot;&quot; %40x.rsp",
          "<EnableASAN>true", "<XdkEditionTarget>250400", "<MGCCompile Include=", "<LocalDebuggerCommandArguments>"}) {
        NATPY_CHECK(contains(text, part));
    }
    const std::optional<vs::Configuration> back = vs::from_json(vs::to_json(c));
    NATPY_REQUIRE(back.has_value());
    NATPY_CHECK_EQ(vs::to_json(*back), vs::to_json(c));
    NATPY_CHECK(!vs::from_json("{\"version\": 99}").has_value() && !vs::from_json("[]").has_value());
    NATPY_CHECK(vs::from_json("{\"version\": 1, \"python_sources\": [[\"a\"]]}")->python_sources.size() == 1);

    // Edit and Continue: x64, unoptimized, debug, not LTO, not ASan, not clang-cl.
    c.link = {};
    c.base = {};
    c.base.debug = true;
    c.base.optimize = "0";
    NATPY_CHECK(vs::edit_and_continue(c));
    const auto without = [&](auto change) {
        vs::Configuration other = c;
        change(other);
        return !vs::edit_and_continue(other);
    };
    NATPY_CHECK(without([](auto& o) { o.base.debug = false; }) && without([](auto& o) { o.base.optimize = "1"; }) &&
                without([](auto& o) { o.base.flto = true; }) && without([](auto& o) { o.base.asan = true; }) &&
                without([](auto& o) { o.platform = "Gaming.Desktop.x64"; }) &&
                without([](auto& o) { o.toolset = vs::kClangClToolset; }));

    // A unit's own settings appear only where they differ from the build's.
    const auto unit_text = [&](auto change) {
        vs::Configuration other = c;
        vs::Unit unit;
        unit.source = "elsewhere.cpp";  // not below the generated root
        unit.object = "e.obj";
        unit.cl = other.base;
        change(unit.cl);
        other.units = {unit};
        other.platform = "Gaming.Desktop.x64";
        const std::string all = vs::render_vcxproj("game", {other}, unused_stamp);
        NATPY_CHECK(contains(vs::render_filters({other}), "Generated C++"));
        return all.substr(all.find("elsewhere.cpp"));
    };
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.rtti = true; }), "<RuntimeTypeInfo>true"));
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.c_language = true; }), "<RuntimeTypeInfo></RuntimeTypeInfo>"));
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.debug = false; }), "<DebugInformationFormat>None"));
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.flto = true; }), "<WholeProgramOptimization>true"));
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.section_gc = !cl.section_gc; }), "ObjectFileName"));
    for (const auto& [level, value] : {std::pair("s", "MinSpace"), std::pair("z", "MinSpace"), std::pair("1", "MinSpace"),
                                       std::pair("2", "MaxSpeed")}) {
        const std::string own = unit_text([&, level = std::string(level)](auto& cl) { cl.optimize = level; });
        NATPY_CHECK(contains(own, std::string("<Optimization>") + value));
        NATPY_CHECK_EQ(contains(own, "<FavorSizeOrSpeed>Size"), std::string(value) == "MinSpace" && std::string(level) != "1");
    }
    c.base.optimize = "2";
    c.base.section_gc = false;
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.section_gc = true; }), "<FunctionLevelLinking>true"));
    c.base.section_gc = true;
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.section_gc = false; }), "<FunctionLevelLinking></FunctionLevelLinking>"));
    c.base.enhanced_instruction_set = "AdvancedVectorExtensions";
    NATPY_CHECK(contains(unit_text([](auto& cl) { cl.enhanced_instruction_set.clear(); }), "NotSet"));

    // A unit that cannot be edited while it runs, in a configuration that can.
    vs::Configuration edited = sample("debug", "C:/game/out");
    edited.debug_args.clear();
    edited.debug_env.clear();
    edited.link.library_dirs = {"C:/lib"};
    edited.headers.push_back("C:/game/out/top.h");
    edited.base.debug = true;
    for (auto change : {+[](vs::ClSettings& cl) { cl.optimize = "1"; }, +[](vs::ClSettings& cl) { cl.flto = true; }}) {
        vs::Unit unit;
        unit.source = "/outside/any/root.cpp";
        unit.object = "e.obj";
        unit.cl = edited.base;
        change(unit.cl);
        edited.units = {unit};
        text = vs::render_vcxproj("game", {edited}, unused_stamp);
        NATPY_CHECK(contains(text, "EditAndContinue") && contains(text, "ProgramDatabase"));
        NATPY_CHECK(contains(text, "<AdditionalLibraryDirectories>C:\\lib<"));
        NATPY_CHECK(!contains(text, "LocalDebuggerCommandArguments") && !contains(text, "LocalDebuggerEnvironment"));
    }
    NATPY_CHECK(contains(vs::render_filters({edited}), "Generated C++"));

    // A static library, archived by lib.exe or llvm-lib.
    c.configuration_type = "StaticLibrary";
    for (const bool clang_cl : {false, true}) {
        c.toolset = clang_cl ? vs::kClangClToolset : "v143";
        for (const bool flto : {false, true}) {
            c.link.flto = flto;
            text = vs::render_vcxproj("game", {c}, unused_stamp);
            NATPY_CHECK_EQ(contains(text, "<LinkTimeCodeGeneration>true"), flto && !clang_cl);
        }
    }
    c.configuration_type = "Application";
    NATPY_CHECK(contains(vs::render_vcxproj("game", {c}, unused_stamp), "<LinkTimeCodeGeneration>Default"));
}

void test_installed_visual_studio() {
    const std::filesystem::path dir = std::filesystem::temp_directory_path() / "natpy_vswhere_test";
    std::filesystem::remove_all(dir);
    std::string note;
    natpy::backend::ToolchainHost host;
    // An empty Program Files, not this machine's.
    host.env = [&](const char*) { return std::optional<std::string>((dir / "none").string()); };
    NATPY_CHECK_EQ(vs::toolset_for_version("auto", note, host), "v143");
    NATPY_CHECK(contains(note, "no Visual Studio 2022 or 2026"));
#if !defined(_WIN32)
    for (const auto& [version, toolset] : {std::pair("18.1.2", "v145"), std::pair("17.9", "v143"), std::pair("16.4", "v143")}) {
        const std::filesystem::path vswhere = dir / version / "Microsoft Visual Studio" / "Installer" / "vswhere.exe";
        std::filesystem::create_directories(vswhere.parent_path());
        std::ofstream(vswhere) << "#!/bin/sh\necho " << version << "\n";
        std::filesystem::permissions(vswhere, std::filesystem::perms::owner_all);
        host.env = [&, root = (dir / version).string()](const char* name) {
            return std::string(name) == "ProgramFiles(x86)" ? std::optional<std::string>(root) : std::nullopt;
        };
        note.clear();
        NATPY_CHECK_EQ(vs::toolset_for_version("auto", note, host), toolset);
        NATPY_CHECK_EQ(note.empty(), std::string(version) != "16.4");
    }
#endif
    std::filesystem::remove_all(dir);
}

// What stops a project directory from being written, or read back.
void test_project_directory_failures() {
    const std::filesystem::path dir = std::filesystem::temp_directory_path() / "natpy_vcxproj_failures";
    std::filesystem::remove_all(dir);
    const vs::Configuration c = sample("debug", "C:/game/d");
    std::filesystem::create_directories(dir / "natpy" / "debug.json" / "x");
    NATPY_CHECK(contains(vs::write_project(dir.string(), "game", c), "cannot record the configuration"));
    NATPY_CHECK(contains(vs::render_project_dir(dir.string(), "game", {}), "cannot remove"));
    std::filesystem::remove_all(dir / "natpy");
    std::filesystem::create_directories(dir / "natpy");
    std::ofstream(dir / "natpy" / "old.json") << "{";
    std::ofstream(dir / "natpy" / "notes.txt") << "x";
    NATPY_CHECK(contains(vs::render_project_dir(dir.string(), "game", {}), "no configuration is recorded"));
    std::filesystem::create_directories(dir / "game.sln" / "x");
    NATPY_CHECK(contains(vs::write_project(dir.string(), "game", c), "cannot write the Visual Studio project"));
    std::filesystem::remove_all(dir);
}

int main() {
    test_flag_spellings();
    test_every_setting();
    test_installed_visual_studio();
    test_project_directory_failures();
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
        std::string note;
        NATPY_CHECK_EQ(vs::toolset_for_version("2022", note), "v143");
        NATPY_CHECK_EQ(vs::toolset_for_version("2026", note), "v145");
        NATPY_CHECK(note.empty());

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
        const std::string text = vs::render_vcxproj("game", {c}, unused_stamp);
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
        const std::string text = vs::render_vcxproj("game", {debug, xbox}, stamp);
        NATPY_CHECK_EQ(stamp.size(), std::size_t{16});
        NATPY_CHECK(contains(text, "<NatPyProjectStamp>" + stamp + "</NatPyProjectStamp>"));
        std::string again;
        NATPY_CHECK_EQ(vs::render_vcxproj("game", {debug, xbox}, again), text);   // deterministic, GUIDs too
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
