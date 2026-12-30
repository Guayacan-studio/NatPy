// driver_toolchain_test.cpp -- how natpy finds and drives a compiler on each kind of host (src/backend/cxx_invoke.{h,cpp},
// section_gc.h): the host is an input of the lookup and of the command lines, so Windows, Linux and macOS are all checked
// on any machine, with stand-in tools where one has to run (skipped on Windows, which cannot run a script by name).
// cxx_invoke_msvc_test.cpp checks cl.exe's command lines.

#include <algorithm>
#include <filesystem>
#include <map>
#include <optional>
#include <string>
#include <vector>

#include "../../src/backend/cxx_invoke.h"
#include "test_check.h"
#include "test_files.h"

namespace fs = std::filesystem;
using namespace natpy::backend;
using natpy::test::TempDir;
using natpy::test::write;

namespace {

using Names = std::vector<std::string>;

bool has(const Names& list, const std::string& item) { return std::find(list.begin(), list.end(), item) != list.end(); }

std::string join(const Names& list) {
    std::string text;
    for (const std::string& item : list) text += (text.empty() ? "" : " ") + item;
    return text;
}

ToolchainHost host_of(HostPlatform platform, std::map<std::string, std::string> variables = {}) {
    ToolchainHost host;
    host.platform = platform;
    host.env = [variables](const char* name) -> std::optional<std::string> {
        const auto it = variables.find(name);
        if (it == variables.end()) return std::nullopt;
        return it->second;
    };
    return host;
}

#if !defined(_WIN32)
std::string script(const fs::path& path, const std::string& body) {
    write(path, "#!/bin/sh\n" + body + "\n");
    fs::permissions(path, fs::perms::owner_all);
    return path.generic_string();
}
#endif

void test_command_lines() {
    ResolvedToolchain clang;
    clang.cxx_path = "clang++";
    clang.compiler_type = CompilerType::Clang;
    clang.host = HostPlatform::Linux;
    CxxInvokeRequest object;
    object.emit_kind = EmitKind::Object;
    object.optimize = "2";
    object.debug = true;
    object.include_dirs = {"/inc"};
    object.cxxflags = {"-DX", ""};
    object.source_files = {"m.cpp"};
    object.output = "m.o";
    object.dep_file = "m.d";
    NATPY_CHECK_EQ(join(build_cxx_argv(object, clang)),
                   std::string("clang++ -std=c++20 -fno-rtti -ffp-contract=fast -O2 -g -I/inc -DX m.cpp -c -o m.o -MD -MF m.d"));
    object.round_each_op = true;
    NATPY_CHECK(has(build_cxx_argv(object, clang), "-ffp-contract=off"));
    object.native_source = true;
    object.rtti = true;
    NATPY_CHECK(!has(build_cxx_argv(object, clang), "-fno-rtti") && !has(build_cxx_argv(object, clang), "-ffp-contract=off"));
    object.rtti = false;
    NATPY_CHECK(has(build_cxx_argv(object, clang), "-fno-rtti"));
    const std::pair<SourceLanguage, const char*> languages[] = {
        {SourceLanguage::C, "c"}, {SourceLanguage::ObjC, "objective-c"}, {SourceLanguage::ObjCxx, "objective-c++"}};
    for (const auto& [language, name] : languages) {
        object.language = language;
        const Names argv = build_cxx_argv(object, clang);
        const auto x = std::find(argv.begin(), argv.end(), "-x");
        NATPY_REQUIRE(x != argv.end());
        NATPY_CHECK_EQ(*(x + 1), std::string(name));
        NATPY_CHECK_EQ(has(argv, "-std=c++20"), language == SourceLanguage::ObjCxx);
    }

    // ccache goes in front of a compile, with its whole configuration, and never of a link.
    object = {};
    object.emit_kind = EmitKind::Object;
    object.source_files = {"m.cpp"};
    object.output = "m.o";
    clang.cache = {"ccache", 4, 9};
    Names argv = build_cxx_argv(object, clang);
    NATPY_CHECK(argv[0] == "ccache" && has(argv, "compiler_check=content") && !has(argv, "depend_mode=true"));
    object.dep_file = "m.d";
    NATPY_CHECK(has(build_cxx_argv(object, clang), "depend_mode=true"));
    object.no_cache_wrapper = true;
    NATPY_CHECK_EQ(build_cxx_argv(object, clang)[0], std::string("clang++"));
    CxxInvokeRequest link;
    link.emit_kind = EmitKind::Binary;
    link.source_files = {"m.o"};
    link.output = "app";
    NATPY_CHECK_EQ(build_cxx_argv(link, clang)[0], std::string("clang++"));
    object.no_cache_wrapper = false;
    object.output = "\xC3\xB1.o";
    clang.host = HostPlatform::Windows;
    NATPY_CHECK_EQ(build_cxx_argv(object, clang)[0], std::string("clang++"));
    clang.host = HostPlatform::Linux;
    clang.cache = {};
    const CacheTool old{"ccache", 4, 11};
    const CacheTool fresh{"ccache", 4, 12};
    NATPY_CHECK(!cache_wrapper_takes({"a", "\xC3\xB1"}, HostPlatform::Windows, old));
    NATPY_CHECK(cache_wrapper_takes({"a"}, HostPlatform::Windows, old));
    NATPY_CHECK(cache_wrapper_takes({"\xC3\xB1"}, HostPlatform::Windows, fresh));
    NATPY_CHECK(cache_wrapper_takes({"\xC3\xB1"}, HostPlatform::Linux, old));

    // The precompiled header: Clang is told where to write it, GCC names it itself.
    CxxInvokeRequest pch;
    pch.emit_kind = EmitKind::Pch;
    pch.flto = true;
    pch.source_files = {"p.h"};
    pch.output = "p.h.pch";
    argv = build_cxx_argv(pch, clang);
    NATPY_CHECK(has(argv, "c++-header") && has(argv, "p.h.pch") && !has(argv, "-flto=thin"));
    ResolvedToolchain gcc = clang;
    gcc.compiler_type = CompilerType::GCC;
    NATPY_CHECK(!has(build_cxx_argv(pch, gcc), "p.h.pch"));

    // LTO, with the cache spelled for the linker that reads it.
    link.flto = true;
    NATPY_CHECK(has(build_cxx_argv(link, gcc), "-flto") && has(build_cxx_argv(link, clang), "-flto=thin"));
    link.lto_cache = "lto";
    NATPY_CHECK(has(build_cxx_argv(link, gcc), "-flto-incremental=lto"));
    NATPY_CHECK(has(build_cxx_argv(link, clang), "-Wl,-plugin-opt,cache-dir=lto"));
    clang.links_with_lld = true;
    NATPY_CHECK(has(build_cxx_argv(link, clang), "-Wl,--thinlto-cache-dir=lto"));
    clang.host = HostPlatform::MacOS;
    NATPY_CHECK(has(build_cxx_argv(link, clang), "-Wl,-cache_path_lto,lto"));
    clang.host = HostPlatform::Windows;
    NATPY_CHECK(has(build_cxx_argv(link, clang), "/lldltocache:lto"));
    link.emit_kind = EmitKind::Shared;
    NATPY_CHECK(has(build_cxx_argv(link, clang), "-shared"));
}

void test_windows_command_lines() {
    CxxInvokeRequest link;
    link.emit_kind = EmitKind::Binary;
    link.optimize = "2";
    link.source_files = {"m.o"};
    link.output = "app";
    ResolvedToolchain mingw;
    mingw.host = HostPlatform::Windows;
    mingw.cxx_path = "clang++.exe";
    mingw.compiler_type = CompilerType::Clang;
    mingw.linker_style = LinkerStyle::LldGnu;
    NATPY_CHECK(has(build_cxx_argv(link, mingw), "-Wl,--stack,8388608") && has(build_cxx_argv(link, mingw), "app"));

    ResolvedToolchain clang_cl = mingw;
    clang_cl.msvc_target = true;
    clang_cl.linker_style = LinkerStyle::LldLink;
    Names argv = build_cxx_argv(link, clang_cl);
    for (const char* flag : {"-fms-runtime-lib=dll", "-fuse-ld=lld", "app.exe", "-Wl,/STACK:8388608", "-Wl,/OPT:REF"}) {
        NATPY_CHECK(has(argv, flag));
    }
    NATPY_CHECK(has(argv, kClangMsvcTarget) && !has(argv, "-D_DLL"));
    link.output = "app.dll";
    link.emit_kind = EmitKind::Shared;
    NATPY_CHECK(has(build_cxx_argv(link, clang_cl), "app.dll"));
    // ASan's thunk for the dynamic CRT, and no folding, wherever the sanitizer is named; nor in a debug link.
    const bool folds = has(argv, "-Wl,/OPT:ICF");
    NATPY_CHECK(folds);
    link.cxxflags = {"-fsanitize=undefined"};
    argv = build_cxx_argv(link, clang_cl);
    NATPY_CHECK(!has(argv, "-D_DLL") && !has(argv, "-Wl,/OPT:ICF"));
    link.cxxflags = {"-Wall", "-fsanitize=undefined,address"};
    NATPY_CHECK(has(build_cxx_argv(link, clang_cl), "-D_DLL"));
    link.cxxflags.clear();
    link.ldflags = {"-fsanitize=address"};
    argv = build_cxx_argv(link, clang_cl);
    NATPY_CHECK(has(argv, "-D_DLL") && !has(argv, "-Wl,/OPT:ICF"));
    link.ldflags.clear();
    link.debug = true;
    NATPY_CHECK(!has(build_cxx_argv(link, clang_cl), "-Wl,/OPT:ICF"));
    link.emit_kind = EmitKind::Object;
    NATPY_CHECK(!has(build_cxx_argv(link, clang_cl), "-fuse-ld=lld"));

    // Sections: at -O1 and above, for a linker natpy knows.
    for (const LinkerStyle style : {LinkerStyle::AppleLd, LinkerStyle::LldGnu, LinkerStyle::LldLink}) {
        NATPY_CHECK(section_gc_compile_flags(style, "0").empty() && section_gc_compile_flags(style, "").empty());
        NATPY_CHECK(!section_gc_compile_flags(style, "s").empty());
    }
    NATPY_CHECK(section_gc_compile_flags(LinkerStyle::None, "3").empty());
    NATPY_CHECK(section_gc_link_flags(LinkerStyle::None, "3", true).empty());
    NATPY_CHECK(section_gc_link_flags(LinkerStyle::LldGnu, "0", true).empty());
    for (const LinkerStyle style : {LinkerStyle::AppleLd, LinkerStyle::LldGnu}) {
        NATPY_CHECK(section_gc_link_flags(style, "3", true) != section_gc_link_flags(style, "3", false));
    }
    link.emit_kind = EmitKind::Shared;
    link.debug = false;
    link.section_gc = false;
    NATPY_CHECK(!has(build_cxx_argv(link, clang_cl), "-Wl,/OPT:REF"));
    ResolvedToolchain msvc;
    msvc.cxx_path = "cl.exe";
    msvc.compiler_type = CompilerType::MSVC;
    link.section_gc = true;
    link.ldflags = {"/INFERASANLIBS", "/fsanitize=address", ""};
    NATPY_CHECK(!has(build_cxx_argv(link, msvc), "/OPT:ICF"));
    link.optimize.clear();
    NATPY_CHECK(!has(build_cxx_argv(link, msvc), "/O2"));

    // The archivers.
    const ToolchainHost bare = host_of(HostPlatform::Windows);
    NATPY_CHECK_EQ(join(archive_command({"a.o", "b.o"}, "x.lib", CompilerType::MSVC, "", bare)),
                   std::string("lib.exe /NOLOGO /OUT:x.lib a.o b.o"));
    NATPY_CHECK_EQ(join(archive_command({"a.o"}, "x.a", CompilerType::Clang, "", bare)), std::string("llvm-ar.exe rcs x.a a.o"));
    NATPY_CHECK_EQ(join(archive_command({"a.o"}, "x.a", CompilerType::Clang, "my-ar", bare)), std::string("my-ar rcs x.a a.o"));
    NATPY_CHECK_EQ(join(archive_command({"a.o"}, "x.a", CompilerType::MSVC, "", host_of(HostPlatform::Linux))),
                   std::string("ar rcs x.a a.o"));
}

void test_locate_toolchain() {
    TempDir dir;
    const std::string bin = (dir.path() / "bin").string();
    const auto locate = [&](const ToolchainHost& host, const std::string& cxx = "",
                            WindowsToolchain toolchain = WindowsToolchain::Mingw) {
        CxxInvokeRequest request;
        request.cxx = cxx;
        request.windows_toolchain = toolchain;
        return resolve_toolchain(request, host);
    };

    NATPY_CHECK(!this_host().env("NATPY_TEST_UNSET_VARIABLE").has_value() && this_host().env("PATH").has_value());

    // Nothing installed: the name natpy looked for, not found.
    ResolvedToolchain rt = locate(host_of(HostPlatform::Linux));
    NATPY_CHECK(!rt.found && rt.cxx_path == "clang++" && rt.compiler_type == CompilerType::Unknown);
    rt = locate(host_of(HostPlatform::Windows));
    NATPY_CHECK(!rt.found && rt.cxx_path == "clang++.exe" && rt.how == "autodetect:windows");
    rt = locate(host_of(HostPlatform::Windows), "", WindowsToolchain::Msvc);
    NATPY_CHECK(!rt.found && rt.cxx_path == "cl.exe" && uses_cl_syntax(rt) && rt.cache.exe.empty());
    // The machine running this may have a Visual Studio of its own.
    const std::pair<const std::string, std::string> no_studio{"ProgramFiles(x86)", (dir.path() / "none").string()};
    rt = locate(host_of(HostPlatform::Windows, {no_studio}), "", WindowsToolchain::ClangCl);
    NATPY_CHECK(!rt.found && rt.msvc_target && rt.how.find("was found, pass --cxx") != std::string::npos);
    rt = locate(host_of(HostPlatform::MacOS));
    NATPY_CHECK(rt.cxx_path == "/usr/bin/clang++" && rt.linker_style == LinkerStyle::AppleLd);
    rt = locate(host_of(HostPlatform::Linux), "no/such/clang++");
    NATPY_CHECK(!rt.found && rt.cxx_path == "no/such/clang++" && rt.how == "user-supplied");

    // Windows: `.exe` first, `;` between directories, and no permission to look at.
    write(dir.path() / "bin" / "clang++.exe", "");
    write(dir.path() / "bin" / "cl", "");
    const ToolchainHost windows = host_of(HostPlatform::Windows, {{"PATH", ";/none;" + bin}});
    rt = locate(windows);
    NATPY_CHECK(rt.found && fs::path(rt.cxx_path).filename() == "clang++.exe" && rt.linker_style == LinkerStyle::LldGnu);
    rt = locate(windows, "", WindowsToolchain::Msvc);
    NATPY_CHECK(rt.found && fs::path(rt.cxx_path).filename() == "cl" && rt.linker_style == LinkerStyle::None);
    rt = locate(windows, "C:\\vs\\CL.exe");
    NATPY_CHECK(!rt.found);
    // A recipe for every host names the program without `.exe`.
    rt = locate(windows, bin + "/clang++");
    NATPY_CHECK(rt.found && rt.cxx_path == bin + "/clang++.exe");
    rt = locate(windows, bin + "/clang++.exe");
    NATPY_CHECK(rt.found && rt.cxx_path == bin + "/clang++.exe");

    // clang-cl: the Visual Studio whose environment is active, then the one vswhere names, with the llvm-ar beside it.
    const fs::path tools = fs::path("Tools") / "Llvm" / "x64" / "bin";
    write(dir.path() / "VC" / tools / "clang++.exe", "");
    write(dir.path() / "VC" / tools / "llvm-ar.exe", "");
    const auto clang_cl = [&](std::map<std::string, std::string> variables) {
        return locate(host_of(HostPlatform::Windows, std::move(variables)), "", WindowsToolchain::ClangCl);
    };
    rt = clang_cl({{"VCINSTALLDIR", (dir.path() / "VC").string()}});
    NATPY_CHECK(rt.found && rt.ar_path.find("llvm-ar.exe") != std::string::npos && rt.linker_style == LinkerStyle::LldLink);
    NATPY_CHECK(!clang_cl({no_studio, {"VCINSTALLDIR", (dir.path() / "none").string()}}).found);
#if !defined(_WIN32)
    const auto visual_studio = [&](const std::string& program_files, const std::string& body) {
        script(dir.path() / program_files / "Microsoft Visual Studio" / "Installer" / "vswhere.exe", body);
        return clang_cl({{"ProgramFiles(x86)", (dir.path() / program_files).string()}});
    };
    NATPY_CHECK(visual_studio("pf", "printf '" + dir.path().string() + "\\r\\nsecond\\r\\n'").found);
    NATPY_CHECK(visual_studio("pf", "exit 1").found);  // asked once
    NATPY_CHECK(!visual_studio("failing", "exit 1").found);

    // Elsewhere only a file that can be executed counts, and the banner tells the family.
    const ToolchainHost linux_host = host_of(HostPlatform::Linux, {{"PATH", "/none:" + bin}});
    write(dir.path() / "bin" / "clang++", "not a program");
    NATPY_CHECK(!locate(linux_host).found);
    fs::create_directories(dir.path() / "bin" / "g++");
    NATPY_CHECK(!locate(linux_host, "g++").found);
    script(dir.path() / "bin" / "clang++", "echo clang version 19");
    rt = locate(linux_host);
    NATPY_CHECK(rt.found && rt.compiler_type == CompilerType::Clang && rt.linker_style == LinkerStyle::None);
    for (const auto& [banner, type] : {std::pair("Apple Clang", CompilerType::Clang), std::pair("gcc 14", CompilerType::GCC),
                                       std::pair("(GCC) 14", CompilerType::GCC), std::pair("g++ 14", CompilerType::GCC),
                                       std::pair("tcc", CompilerType::Unknown)}) {
        const std::string cxx = script(dir.path() / "own" / "cc", std::string("echo '") + banner + "'");
        NATPY_CHECK(locate(linux_host, cxx).compiler_type == type);
    }
    NATPY_CHECK(locate(linux_host, script(dir.path() / "own" / "cc", "echo clang; exit 3")).compiler_type ==
                CompilerType::Unknown);
    // --windows-toolchain means nothing off Windows, and clang-cl is a Clang.
    const std::string clang = script(dir.path() / "own" / "clang", "echo clang");
    NATPY_CHECK(!locate(linux_host, clang, WindowsToolchain::ClangCl).msvc_target);
    NATPY_CHECK(locate(windows, clang, WindowsToolchain::ClangCl).msvc_target);
    NATPY_CHECK(!locate(windows, script(dir.path() / "own" / "gcc", "echo gcc"), WindowsToolchain::ClangCl).msvc_target);
    NATPY_CHECK(locate(windows, clang, WindowsToolchain::Msvc).linker_style == LinkerStyle::None);

    // On Linux a ThinLTO link asks the driver which linker it runs.
    CxxInvokeRequest link;
    link.emit_kind = EmitKind::Shared;
    link.flto = true;
    link.lto_cache = "lto";
    link.cxx = script(dir.path() / "own" / "lld", "echo clang; echo ' \"/usr/bin/ld.lld\" \"-o\"'");
    NATPY_CHECK(resolve_toolchain(link, linux_host).links_with_lld);
    link.cxx = script(dir.path() / "own" / "gnu", "echo clang; echo ' \"/usr/bin/ld\" \"-o\"'; echo ' \"unterminated'");
    NATPY_CHECK(!resolve_toolchain(link, linux_host).links_with_lld);
    link.emit_kind = EmitKind::Object;
    NATPY_CHECK(!resolve_toolchain(link, linux_host).links_with_lld);
    link.emit_kind = EmitKind::Shared;
    link.lto_cache.clear();
    NATPY_CHECK(!resolve_toolchain(link, linux_host).links_with_lld);
    link.flto = false;
    NATPY_CHECK(!resolve_toolchain(link, linux_host).links_with_lld);

    // ccache: found on PATH, and new enough to be configured on its command line.
    for (const auto& [banner, usable] : {std::pair("ccache version 4.8", true), std::pair("ccache version 5.0.1", true),
                                         std::pair("ccache version 4.7.9", false), std::pair("ccache version x", false),
                                         std::pair("sccache 0.8", false)}) {
        script(dir.path() / "bin" / "ccache", std::string("echo ") + banner);
        NATPY_CHECK_EQ(!find_cache_tool(linux_host).exe.empty(), usable);
    }
    NATPY_CHECK(find_cache_tool(host_of(HostPlatform::Linux)).exe.empty());

    // What a command that fails or never starts leaves.
    const std::string out = (dir.path() / "x.a").string();
    ArchiveResult archived = create_static_archive({"a.o"}, out, false, CompilerType::Clang, "/no/such/ar");
    NATPY_CHECK(!archived.ok && archived.combined_output.find("natpy backend: cannot execute") != std::string::npos);
    write(out, "stale");
    archived = create_static_archive({"a.o"}, out, false, CompilerType::Clang,
                                     script(dir.path() / "own" / "ar", "echo broken; exit 4"));
    NATPY_CHECK(!archived.ok && archived.exit_code == 4 && archived.combined_output == "broken\n" && !fs::exists(out));
    rt.cxx_path = script(dir.path() / "own" / "banner", "echo \"[$*]\"");
    NATPY_CHECK_EQ(compiler_banner(rt), std::string("[--version]\n"));
    rt.compiler_type = CompilerType::MSVC;
    NATPY_CHECK_EQ(compiler_banner(rt), std::string("[]\n"));
    CxxInvokeRequest run;
    run.emit_kind = EmitKind::Object;
    run.source_files = {"m.cpp"};
    run.output = "m.o";
    run.no_cache_wrapper = true;
    run.cxx = "/no/such/clang++";
    NATPY_CHECK_EQ(invoke_backend(run).error_message, std::string("toolchain not found: /no/such/clang++ (user-supplied)"));
    run.cxx = script(dir.path() / "own" / "failing", "echo no; exit 2");
    const CxxInvokeResult failed = invoke_backend(run);
    NATPY_CHECK(!failed.ok && failed.exit_code == 2 && failed.combined_output == "no\n" && failed.error_message.empty());
#endif
}

}  // namespace

int main() {
    test_command_lines();
    test_windows_command_lines();
    test_locate_toolchain();
    return natpy::test::finish("driver_toolchain_test");
}
