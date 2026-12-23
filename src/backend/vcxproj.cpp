#include "vcxproj.h"

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <map>
#include <set>
#include <sstream>
#include <tuple>

#include "../codegen/writer.h"
#include "../frontend/json.h"
#include "process.h"
#include "section_gc.h"

namespace natpy::backend::vs {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

namespace {

// Bumped when the recorded configuration changes shape; a record of another version is rendered from no more.
constexpr int64_t kRecordVersion = 1;

std::uint64_t fnv1a64(const std::string& text, std::uint64_t seed = 1469598103934665603ULL) {
    std::uint64_t hash = seed;
    for (unsigned char c : text) {
        hash ^= c;
        hash *= 1099511628211ULL;
    }
    return hash;
}

std::string hex(std::uint64_t value, int digits) {
    static const char* kDigits = "0123456789ABCDEF";
    std::string out(static_cast<std::size_t>(digits), '0');
    for (int i = digits - 1; i >= 0; --i) {
        out[static_cast<std::size_t>(i)] = kDigits[value & 0xF];
        value >>= 4;
    }
    return out;
}

// A GUID that depends only on `key`, so regenerating a project keeps the identities Visual Studio stores.
std::string stable_guid(const std::string& key) {
    const std::string a = hex(fnv1a64(key), 16);
    const std::string b = hex(fnv1a64(key, 0x9E3779B97F4A7C15ULL), 16);
    return "{" + a.substr(0, 8) + "-" + a.substr(8, 4) + "-" + a.substr(12, 4) + "-" + b.substr(0, 4) + "-" +
           b.substr(4, 12) + "}";
}

bool starts_with_ci(const std::string& text, const std::string& prefix) {
    if (text.size() < prefix.size()) return false;
    for (std::size_t i = 0; i < prefix.size(); ++i) {
        if (std::tolower(static_cast<unsigned char>(text[i])) != std::tolower(static_cast<unsigned char>(prefix[i]))) {
            return false;
        }
    }
    return true;
}

bool ends_with_ci(const std::string& text, const std::string& suffix) {
    if (text.size() < suffix.size()) return false;
    return starts_with_ci(text.substr(text.size() - suffix.size()), suffix);
}

std::string upper(std::string text) {
    for (char& c : text) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
    return text;
}

// A compile flag is spelled with `/` or `-` alike by cl.exe.
bool is_switch(const std::string& token, const std::string& name) {
    return token.size() > name.size() && (token[0] == '/' || token[0] == '-') && token.compare(1, name.size(), name) == 0;
}

// `/NAME`, `/NAME:value` or `-NAME...`, as opposed to a file (which an absolute POSIX path also starts with `/`).
bool is_option(const std::string& token) {
    if (token.empty() || (token[0] != '/' && token[0] != '-')) return false;
    std::size_t i = 1;
    while (i < token.size() && (std::isalnum(static_cast<unsigned char>(token[i])) || token[i] == '_')) ++i;
    return i > 1 && (i == token.size() || token[i] == ':' || token[0] == '-');
}

std::string windows_path(std::string path) {
    std::replace(path.begin(), path.end(), '/', '\\');
    return path;
}

// MSBuild's own escaping, so a value reaches the tool as written: these characters are otherwise property and
// item syntax, and `;` separates the elements of a list.
std::string msbuild_escape(const std::string& text) {
    std::string out;
    for (char c : text) {
        switch (c) {
            case '%': out += "%25"; break;
            case '$': out += "%24"; break;
            case '@': out += "%40"; break;
            case ';': out += "%3B"; break;
            case '\'': out += "%27"; break;
            default: out += c;
        }
    }
    return out;
}

std::string xml_escape(const std::string& text) {
    std::string out;
    for (char c : text) {
        switch (c) {
            case '&': out += "&amp;"; break;
            case '<': out += "&lt;"; break;
            case '>': out += "&gt;"; break;
            case '"': out += "&quot;"; break;
            default: out += c;
        }
    }
    return out;
}

// The text of an element: MSBuild-escaped, then XML-escaped.
std::string value(const std::string& text) { return xml_escape(msbuild_escape(text)); }

std::string list_value(const std::vector<std::string>& items) {
    std::string out;
    for (const std::string& item : items) {
        if (!out.empty()) out += ';';
        out += msbuild_escape(item);
    }
    return xml_escape(out);
}

// One command-line token for AdditionalOptions, quoted as cl.exe and link.exe read it.
std::string command_token(const std::string& token) {
    if (!token.empty() && token.find_first_of(" \t\"") == std::string::npos) return token;
    std::string out = "\"";
    std::size_t backslashes = 0;
    for (char c : token) {
        if (c == '\\') {
            ++backslashes;
            continue;
        }
        if (c == '"') {
            out.append(backslashes * 2 + 1, '\\');
            out += '"';
        } else {
            out.append(backslashes, '\\');
            out += c;
        }
        backslashes = 0;
    }
    out.append(backslashes * 2, '\\');
    out += '"';
    return out;
}

std::string options_value(const std::vector<std::string>& tokens) {
    std::string out;
    for (const std::string& token : tokens) {
        if (!out.empty()) out += ' ';
        out += command_token(token);
    }
    return value(out);
}

std::string enhanced_instruction_set(const std::string& arch) {
    const std::string a = upper(arch);
    if (a == "SSE") return "StreamingSIMDExtensions";
    if (a == "SSE2") return "StreamingSIMDExtensions2";
    if (a == "AVX") return "AdvancedVectorExtensions";
    if (a == "AVX2") return "AdvancedVectorExtensions2";
    if (a == "AVX512") return "AdvancedVectorExtensions512";
    if (a == "IA32") return "NoExtensions";
    return {};
}

std::string subsystem_value(const std::string& name) {
    const std::string n = upper(name);
    if (n == "CONSOLE") return "Console";
    if (n == "WINDOWS") return "Windows";
    if (n == "NATIVE") return "Native";
    return {};
}

std::string optimization_value(const std::string& level) {
    if (level == "0") return "Disabled";
    if (level == "1" || level == "s" || level == "z") return "MinSpace";
    return "MaxSpeed";
}

bool favor_size(const std::string& level) { return level == "s" || level == "z"; }

std::string debug_format(const Configuration& config, const ClSettings& cl) {
    if (!cl.debug) return "None";
    if (edit_and_continue(config) && cl.optimize == "0" && !cl.flto) return "EditAndContinue";
    return "ProgramDatabase";
}

bool local_debugger(const std::string& platform) { return platform == "x64" || platform == "Gaming.Desktop.x64"; }

std::string generated_relative(const Configuration& config, const std::string& path) {
    std::error_code ec;
    const fs::path rel = fs::path(path).lexically_relative(fs::path(config.generated_root));
    if (ec || rel.empty() || rel.string().rfind("..", 0) == 0) return fs::path(path).filename().string();
    return rel.string();
}

std::string condition(const Configuration& config) {
    return "'$(Configuration)|$(Platform)'=='" + msbuild_escape(config.name) + "|" + config.platform + "'";
}

// ----- JSON -----------------------------------------------------------------------------------------------------

json::JsonValue str(const std::string& s) { return json::JsonValue(s); }

json::JsonValue strs(const std::vector<std::string>& items) {
    json::JsonArray array;
    for (const std::string& item : items) array.emplace_back(item);
    return json::JsonValue(std::move(array));
}

json::JsonValue cl_json(const ClSettings& cl) {
    json::JsonObject o;
    o.emplace_back("optimize", str(cl.optimize));
    o.emplace_back("debug", json::JsonValue(cl.debug));
    o.emplace_back("flto", json::JsonValue(cl.flto));
    o.emplace_back("section_gc", json::JsonValue(cl.section_gc));
    o.emplace_back("asan", json::JsonValue(cl.asan));
    o.emplace_back("c", json::JsonValue(cl.c_language));
    o.emplace_back("rtti", json::JsonValue(cl.rtti));
    o.emplace_back("pch_header", str(cl.pch_header));
    o.emplace_back("include_dirs", strs(cl.include_dirs));
    o.emplace_back("defines", strs(cl.defines));
    o.emplace_back("disabled_warnings", strs(cl.disabled_warnings));
    o.emplace_back("arch", str(cl.enhanced_instruction_set));
    o.emplace_back("options", strs(cl.options));
    return json::JsonValue(std::move(o));
}

std::string get_str(const json::JsonValue& o, const char* key) {
    const json::JsonValue* v = o.find(key);
    return v != nullptr && v->type() == json::JsonType::String ? v->as_string() : std::string();
}

bool get_bool(const json::JsonValue& o, const char* key) {
    const json::JsonValue* v = o.find(key);
    return v != nullptr && v->type() == json::JsonType::Bool && v->as_bool();
}

std::vector<std::string> get_strs(const json::JsonValue& o, const char* key) {
    std::vector<std::string> out;
    const json::JsonValue* v = o.find(key);
    if (v == nullptr || v->type() != json::JsonType::Array) return out;
    for (const json::JsonValue& item : v->as_array()) {
        if (item.type() == json::JsonType::String) out.push_back(item.as_string());
    }
    return out;
}

ClSettings cl_from_json(const json::JsonValue& o) {
    ClSettings cl;
    cl.optimize = get_str(o, "optimize");
    cl.debug = get_bool(o, "debug");
    cl.flto = get_bool(o, "flto");
    cl.section_gc = get_bool(o, "section_gc");
    cl.asan = get_bool(o, "asan");
    cl.c_language = get_bool(o, "c");
    cl.rtti = get_bool(o, "rtti");
    cl.pch_header = get_str(o, "pch_header");
    cl.include_dirs = get_strs(o, "include_dirs");
    cl.defines = get_strs(o, "defines");
    cl.disabled_warnings = get_strs(o, "disabled_warnings");
    cl.enhanced_instruction_set = get_str(o, "arch");
    cl.options = get_strs(o, "options");
    return cl;
}

// ----- rendering --------------------------------------------------------------------------------------------------

void element(std::ostream& out, int indent, const std::string& name, const std::string& text) {
    out << std::string(static_cast<std::size_t>(indent), ' ') << "<" << name << ">" << text << "</" << name << ">\n";
}

// The ClCompile metadata of `cl`; with `base`, only what differs from it (an item's own metadata).
void render_cl(std::ostream& out, int indent, const Configuration& config, const ClSettings& cl,
               const ClSettings* base) {
    auto differs = [&](auto ClSettings::* field) { return base == nullptr || cl.*field != base->*field; };
    if (base == nullptr) {
        element(out, indent, "SuppressStartupBanner", "true");
        element(out, indent, "SDLCheck", "false");
        element(out, indent, "BasicRuntimeChecks", "Default");
        element(out, indent, "SupportJustMyCode", "false");
        element(out, indent, "WarningLevel", "Level1");   // cl.exe's own default
        element(out, indent, "TreatWarningAsError", "false");
        element(out, indent, "RuntimeLibrary", "MultiThreadedDLL");
        element(out, indent, "MultiProcessorCompilation", "true");
    }
    if (differs(&ClSettings::c_language)) {
        element(out, indent, "CompileAs", cl.c_language ? "CompileAsC" : "CompileAsCpp");
        element(out, indent, "ExceptionHandling", cl.c_language ? "false" : "Sync");
        element(out, indent, "ConformanceMode", cl.c_language ? "" : "true");
        element(out, indent, "LanguageStandard", cl.c_language ? "Default" : "stdcpp20");
        // build_msvc_argv's /Zc:inline (C++ only).
        element(out, indent, "RemoveUnreferencedCodeData", cl.c_language ? "" : "true");
    }
    if (differs(&ClSettings::c_language) || differs(&ClSettings::rtti)) {
        element(out, indent, "RuntimeTypeInfo", cl.c_language ? "" : (cl.rtti ? "true" : "false"));
    }
    if (differs(&ClSettings::optimize)) {
        element(out, indent, "Optimization", optimization_value(cl.optimize));
        element(out, indent, "FavorSizeOrSpeed", favor_size(cl.optimize) ? "Size" : "Neither");
    }
    const bool section_gc = cl.section_gc && section_gc_for(cl.optimize);
    const bool base_section_gc = base != nullptr && base->section_gc && section_gc_for(base->optimize);
    // Unset rather than false: classic passes no /Gy-, which /ZI refuses.
    if ((base == nullptr && section_gc) || (base != nullptr && section_gc != base_section_gc)) {
        element(out, indent, "FunctionLevelLinking", section_gc ? "true" : "");
    }
    if (base == nullptr || differs(&ClSettings::debug) || differs(&ClSettings::optimize) ||
        differs(&ClSettings::flto)) {
        const std::string format = debug_format(config, cl);
        if (base == nullptr || format != debug_format(config, *base)) {
            element(out, indent, "DebugInformationFormat", format);
        }
    }
    if (differs(&ClSettings::flto)) element(out, indent, "WholeProgramOptimization", cl.flto ? "true" : "false");
    if (differs(&ClSettings::include_dirs)) {
        std::vector<std::string> dirs;
        for (const std::string& dir : cl.include_dirs) dirs.push_back(windows_path(dir));
        element(out, indent, "AdditionalIncludeDirectories", list_value(dirs));
    }
    if (differs(&ClSettings::defines)) element(out, indent, "PreprocessorDefinitions", list_value(cl.defines));
    if (differs(&ClSettings::disabled_warnings)) {
        element(out, indent, "DisableSpecificWarnings", list_value(cl.disabled_warnings));
    }
    if (differs(&ClSettings::enhanced_instruction_set)) {
        element(out, indent, "EnableEnhancedInstructionSet",
                cl.enhanced_instruction_set.empty() ? "NotSet" : cl.enhanced_instruction_set);
    }
    if (differs(&ClSettings::pch_header)) {
        if (cl.pch_header.empty()) {
            element(out, indent, "PrecompiledHeader", "NotUsing");
            element(out, indent, "ForcedIncludeFiles", "");
        } else {
            element(out, indent, "PrecompiledHeader", "Use");
            element(out, indent, "PrecompiledHeaderFile", value(cl.pch_header));
            element(out, indent, "PrecompiledHeaderOutputFile", "$(IntDir)natpy_pch.pch");
            element(out, indent, "ForcedIncludeFiles", value(cl.pch_header));
        }
    }
    // /Gw has no property; it travels with the section setting.
    std::vector<std::string> options = cl.options;
    if (section_gc) options.insert(options.begin(), "/Gw");
    std::vector<std::string> base_options;
    if (base != nullptr) {
        base_options = base->options;
        if (base_section_gc) base_options.insert(base_options.begin(), "/Gw");
    }
    if (base == nullptr || options != base_options) {
        element(out, indent, "AdditionalOptions", options_value(options));
    }
}

void render_link(std::ostream& out, const Configuration& config) {
    const LinkSettings& link = config.link;
    std::vector<std::string> deps;
    for (const std::string& d : link.dependencies) deps.push_back(windows_path(d));
    std::vector<std::string> dirs;
    for (const std::string& d : link.library_dirs) dirs.push_back(windows_path(d));
    if (config.configuration_type == "StaticLibrary") {
        out << "    <Lib>\n";
        element(out, 6, "SuppressStartupBanner", "true");
        // llvm-lib archives bitcode objects as they are; link.exe's /LTCG is MSVC's whole-program form.
        element(out, 6, "LinkTimeCodeGeneration", link.flto && config.toolset != kClangClToolset ? "true" : "false");
        element(out, 6, "AdditionalDependencies", list_value(deps));
        element(out, 6, "AdditionalLibraryDirectories", list_value(dirs));
        element(out, 6, "AdditionalOptions", options_value(link.options));
        out << "    </Lib>\n";
        return;
    }
    out << "    <Link>\n";
    element(out, 6, "SuppressStartupBanner", "true");
    element(out, 6, "GenerateDebugInformation", link.debug ? "true" : "false");
    // lld-link optimizes the bitcode objects of a Clang LTO build by itself.
    element(out, 6, "LinkTimeCodeGeneration",
            link.flto && config.toolset != kClangClToolset ? "UseLinkTimeCodeGeneration" : "Default");
    // Spelled both ways, as on the classic link: MSBuild leaves link.exe's own default otherwise (section_gc.h).
    element(out, 6, "StackReserveSize", std::to_string(kWindowsStackReserve));
    element(out, 6, "OptimizeReferences", link.opt_ref ? "true" : "false");
    element(out, 6, "EnableCOMDATFolding", link.opt_icf ? "true" : "false");
    element(out, 6, "AdditionalDependencies", list_value(deps));
    element(out, 6, "AdditionalLibraryDirectories", list_value(dirs));
    element(out, 6, "IgnoreSpecificDefaultLibraries", list_value(link.ignored_libraries));
    if (link.ignore_all_default_libraries) element(out, 6, "IgnoreAllDefaultLibraries", "true");
    if (!link.subsystem.empty()) element(out, 6, "SubSystem", link.subsystem);
    if (!link.entry.empty()) element(out, 6, "EntryPointSymbol", value(link.entry));
    element(out, 6, "AdditionalOptions", options_value(link.options));
    out << "    </Link>\n";
}

std::string path_list(const std::vector<std::string>& entries, const std::string& inherited) {
    std::string out;
    for (const std::string& entry : entries) out += msbuild_escape(windows_path(entry)) + ";";
    return xml_escape(out) + inherited;
}

std::string regen_command(const Configuration& config) {
    std::string out;
    for (const std::string& token : config.regen_argv) {
        if (!out.empty()) out += ' ';
        out += command_token(token);
    }
    return out;
}

}  // namespace

ClSettings classify_compile(const CxxInvokeRequest& req, bool clang_cl) {
    ClSettings cl;
    cl.optimize = req.optimize;
    cl.debug = req.debug;
    cl.flto = req.flto;
    cl.section_gc = req.section_gc;
    cl.c_language = req.language == SourceLanguage::C;
    cl.rtti = compile_rtti(req);
    if (!cl.c_language) cl.pch_header = req.msvc_pch_header;
    cl.include_dirs = req.include_dirs;
    // What build_msvc_argv adds on its own and MSBuild has no property for.
    cl.options.push_back("/bigobj");
    if (!cl.c_language) cl.options.push_back("/Zc:__cplusplus");
    // clang-cl reads MSBuild's WarningLevel (`/W1` at least) as `-Wall`, which the classic build never passes; a
    // variant's own warning flags follow and win.
    if (clang_cl) cl.options.push_back("/clang:-Wno-all");
    const std::vector<std::string>& flags = req.cxxflags;
    for (std::size_t i = 0; i < flags.size(); ++i) {
        const std::string& f = flags[i];
        if (f.empty()) continue;
        auto take_value = [&](const std::string& name) -> std::optional<std::string> {
            if (!is_switch(f, name) && !(f.size() == name.size() + 1 && (f[0] == '/' || f[0] == '-') &&
                                         f.compare(1, name.size(), name) == 0)) {
                return std::nullopt;
            }
            if (f.size() > name.size() + 1) return f.substr(name.size() + 1);
            if (i + 1 < flags.size()) return flags[++i];
            return std::string();
        };
        if (auto define = take_value("D")) {
            cl.defines.push_back(*define);
        } else if (auto dir = take_value("I")) {
            cl.include_dirs.push_back(*dir);
        } else if (is_switch(f, "wd")) {
            cl.disabled_warnings.push_back(f.substr(3));
        } else if (is_switch(f, "arch:") && !enhanced_instruction_set(f.substr(6)).empty()) {
            cl.enhanced_instruction_set = enhanced_instruction_set(f.substr(6));
        } else if (f == "/fsanitize=address" || f == "-fsanitize=address") {
            cl.asan = true;
        } else if (clang_cl && f[0] == '-') {
            cl.options.push_back("/clang:" + f);
        } else {
            cl.options.push_back(f);
        }
    }
    // The ClangCL toolset ignores WholeProgramOptimization: Clang's own option is what makes bitcode objects.
    if (clang_cl && req.flto) cl.options.push_back("-flto=thin");
    return cl;
}

namespace {

// A clang-cl variant's link flags as lld-link reads them: what `-Wl,`/`-Xlinker` forwards, `-L<dir>` as
// `/LIBPATH:`, `-l<name>` as `<name>.lib`. The options only Clang's driver reads (the target, the linker choice, LTO and
// sanitizers, which lld-link picks up from the objects) have nothing to say to lld-link.
std::vector<std::string> lld_link_tokens(const std::vector<std::string>& flags) {
    std::vector<std::string> out;
    for (std::size_t i = 0; i < flags.size(); ++i) {
        const std::string& f = flags[i];
        if (f.rfind("-Wl,", 0) == 0) {
            for (std::size_t pos = 4; pos <= f.size();) {
                const std::size_t comma = std::min(f.find(',', pos), f.size());
                if (comma > pos) out.push_back(f.substr(pos, comma - pos));
                pos = comma + 1;
            }
        } else if (f == "-Xlinker") {
            if (i + 1 < flags.size()) out.push_back(flags[++i]);
        } else if (f.rfind("-L", 0) == 0 && f.rfind("-LIBPATH:", 0) != 0) {
            const std::string dir = f.size() > 2 ? f.substr(2) : (i + 1 < flags.size() ? flags[++i] : std::string());
            if (!dir.empty()) out.push_back("/LIBPATH:" + dir);
        } else if (f.rfind("-l", 0) == 0 && f.size() > 2) {
            out.push_back(f.substr(2) + ".lib");
        } else if (f.rfind("-fuse-ld=", 0) == 0 || f.rfind("-flto", 0) == 0 || f.rfind("-fsanitize", 0) == 0 ||
                   f.rfind("--target=", 0) == 0 || f.rfind("-fms-runtime-lib=", 0) == 0 || f.rfind("-march=", 0) == 0 ||
                   f == "-shared" || f == "-g") {
            continue;
        } else {
            out.push_back(f);
        }
    }
    return out;
}

}  // namespace

LinkSettings classify_link(const CxxInvokeRequest& req, const std::vector<std::string>& compiled, bool clang_cl) {
    LinkSettings link;
    link.debug = req.debug;
    link.flto = req.flto;
    if (req.emit_kind == EmitKind::Binary || req.emit_kind == EmitKind::Shared) {
        const bool sanitizer = std::any_of(req.cxxflags.begin(), req.cxxflags.end(), [](const std::string& f) {
            return f.find("fsanitize") != std::string::npos;
        });
        for (const std::string& f : section_gc_msvc_link_flags(req.section_gc, req.optimize, !req.debug && !sanitizer)) {
            if (f == "/OPT:REF") link.opt_ref = true;
            if (f == "/OPT:ICF") link.opt_icf = true;
        }
    }
    const std::set<std::string> skipped(compiled.begin(), compiled.end());
    for (const std::string& input : req.source_files) {
        if (skipped.count(input) == 0) link.dependencies.push_back(input);
    }
    const std::vector<std::string> ldflags = clang_cl ? lld_link_tokens(req.ldflags) : req.ldflags;
    for (const std::string& f : ldflags) {
        if (f.empty()) continue;
        if (starts_with_ci(f, "/LIBPATH:") || starts_with_ci(f, "-LIBPATH:")) {
            link.library_dirs.push_back(f.substr(9));
        } else if (starts_with_ci(f, "/NODEFAULTLIB:") || starts_with_ci(f, "-NODEFAULTLIB:")) {
            link.ignored_libraries.push_back(f.substr(14));
        } else if (upper(f) == "/NODEFAULTLIB" || upper(f) == "-NODEFAULTLIB") {
            link.ignore_all_default_libraries = true;
        } else if ((starts_with_ci(f, "/SUBSYSTEM:") || starts_with_ci(f, "-SUBSYSTEM:")) &&
                   !subsystem_value(f.substr(11)).empty() && f.find(',') == std::string::npos) {
            link.subsystem = subsystem_value(f.substr(11));
        } else if (starts_with_ci(f, "/ENTRY:") || starts_with_ci(f, "-ENTRY:")) {
            link.entry = f.substr(7);
        } else if (!is_option(f) && (ends_with_ci(f, ".lib") || ends_with_ci(f, ".obj") || ends_with_ci(f, ".o") ||
                                     ends_with_ci(f, ".a"))) {
            link.dependencies.push_back(f);
        } else {
            link.options.push_back(f);
        }
    }
    return link;
}

std::string platform_for_target(const std::string& target) {
    if (target == "xbox-series" || target == "xbox-series-msvc") return "Gaming.Xbox.Scarlett.x64";
    if (target == "xbox-one" || target == "xbox-one-msvc") return "Gaming.Xbox.XboxOne.x64";
    if (target == "windows-gdk-x64" || target == "windows-gdk-x64-clang") return "Gaming.Desktop.x64";
    return "x64";
}

std::string toolset_for_version(const std::string& version, std::string* note) {
    if (version == "2022") return "v143";
    if (version == "2026") return "v145";
#ifdef _WIN32
    std::string program_files;
    if (const char* pf = std::getenv("ProgramFiles(x86)")) program_files = pf;
    if (program_files.empty()) program_files = "C:\\Program Files (x86)";
    const fs::path vswhere = fs::path(program_files) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe";
    std::error_code ec;
    if (fs::exists(vswhere, ec)) {
        const ProcessResult ran = run_process(
            {vswhere.string(), "-latest", "-products", "*", "-requires",
             "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationVersion"});
        // The installation version's major names the release (17 = 2022, 18 = 2026); the product-line property
        // does not (Visual Studio 2026 reports "18" there).
        const int major = ran.spawn_error.empty() && ran.exit_code == 0 ? std::atoi(ran.output.c_str()) : 0;
        if (major >= 18) return "v145";
        if (major == 17) return "v143";
    }
#endif
    if (note != nullptr) {
        *note = "no Visual Studio 2022 or 2026 with the C++ tools was found; the project uses the Visual Studio 2022 "
                "toolset (v143), pass --vs-version to choose";
    }
    return "v143";
}

bool edit_and_continue(const Configuration& config) {
    // clang-cl has no /ZI.
    return config.toolset != kClangClToolset && config.platform == "x64" && config.base.debug && config.base.optimize == "0" && !config.base.flto &&
           !config.base.asan;
}

std::string to_json(const Configuration& config) {
    json::JsonObject o;
    o.emplace_back("version", json::JsonValue(kRecordVersion));
    o.emplace_back("name", str(config.name));
    o.emplace_back("platform", str(config.platform));
    o.emplace_back("toolset", str(config.toolset));
    o.emplace_back("configuration_type", str(config.configuration_type));
    o.emplace_back("output", str(config.output));
    o.emplace_back("int_dir", str(config.int_dir));
    o.emplace_back("generated_root", str(config.generated_root));
    o.emplace_back("pch_header", str(config.pch_header));
    o.emplace_back("base", cl_json(config.base));
    json::JsonArray units;
    for (const Unit& unit : config.units) {
        json::JsonObject u;
        u.emplace_back("source", str(unit.source));
        u.emplace_back("object", str(unit.object));
        u.emplace_back("pch_create", json::JsonValue(unit.pch_create));
        u.emplace_back("cl", cl_json(unit.cl));
        units.emplace_back(std::move(u));
    }
    o.emplace_back("units", json::JsonValue(std::move(units)));
    json::JsonObject l;
    l.emplace_back("debug", json::JsonValue(config.link.debug));
    l.emplace_back("flto", json::JsonValue(config.link.flto));
    l.emplace_back("opt_ref", json::JsonValue(config.link.opt_ref));
    l.emplace_back("opt_icf", json::JsonValue(config.link.opt_icf));
    l.emplace_back("dependencies", strs(config.link.dependencies));
    l.emplace_back("library_dirs", strs(config.link.library_dirs));
    l.emplace_back("ignored_libraries", strs(config.link.ignored_libraries));
    l.emplace_back("ignore_all", json::JsonValue(config.link.ignore_all_default_libraries));
    l.emplace_back("subsystem", str(config.link.subsystem));
    l.emplace_back("entry", str(config.link.entry));
    l.emplace_back("options", strs(config.link.options));
    o.emplace_back("link", json::JsonValue(std::move(l)));
    o.emplace_back("headers", strs(config.headers));
    json::JsonArray py;
    for (const auto& [path, rel] : config.python_sources) py.push_back(strs({path, rel}));
    o.emplace_back("python_sources", json::JsonValue(std::move(py)));
    o.emplace_back("debug_dir", str(config.debug_dir));
    o.emplace_back("debug_args", str(config.debug_args));
    o.emplace_back("debug_env", strs(config.debug_env));
    o.emplace_back("include_path", strs(config.include_path));
    o.emplace_back("library_path", strs(config.library_path));
    o.emplace_back("executable_path", strs(config.executable_path));
    o.emplace_back("game_config", str(config.game_config));
    o.emplace_back("gdk_edition", str(config.gdk_edition));
    o.emplace_back("regen_argv", strs(config.regen_argv));
    o.emplace_back("regen_dir", str(config.regen_dir));

    // One key per line keeps a recorded configuration readable and its diffs small.
    std::ostringstream out;
    out << "{\n";
    for (std::size_t i = 0; i < o.size(); ++i) {
        out << "  " << json::json_quote(o[i].first) << ": ";
        std::function<void(const json::JsonValue&)> write = [&](const json::JsonValue& v) {
            switch (v.type()) {
                case json::JsonType::Null: out << "null"; break;
                case json::JsonType::Bool: out << (v.as_bool() ? "true" : "false"); break;
                case json::JsonType::Int: out << v.as_int(); break;
                case json::JsonType::Double: out << v.as_double(); break;
                case json::JsonType::String: out << json::json_quote(v.as_string()); break;
                case json::JsonType::Array: {
                    out << "[";
                    for (std::size_t j = 0; j < v.as_array().size(); ++j) {
                        if (j > 0) out << ", ";
                        write(v.as_array()[j]);
                    }
                    out << "]";
                    break;
                }
                case json::JsonType::Object: {
                    out << "{";
                    for (std::size_t j = 0; j < v.as_object().size(); ++j) {
                        if (j > 0) out << ", ";
                        out << json::json_quote(v.as_object()[j].first) << ": ";
                        write(v.as_object()[j].second);
                    }
                    out << "}";
                    break;
                }
            }
        };
        write(o[i].second);
        out << (i + 1 < o.size() ? ",\n" : "\n");
    }
    out << "}\n";
    return out.str();
}

std::optional<Configuration> from_json(const std::string& text) {
    json::JsonValue o;
    try {
        o = json::parse(text);
    } catch (const std::exception&) {
        return std::nullopt;
    }
    const json::JsonValue* version = o.find("version");
    if (version == nullptr || version->type() != json::JsonType::Int || version->as_int() != kRecordVersion) {
        return std::nullopt;
    }
    Configuration c;
    c.name = get_str(o, "name");
    c.platform = get_str(o, "platform");
    c.toolset = get_str(o, "toolset");
    c.configuration_type = get_str(o, "configuration_type");
    c.output = get_str(o, "output");
    c.int_dir = get_str(o, "int_dir");
    c.generated_root = get_str(o, "generated_root");
    c.pch_header = get_str(o, "pch_header");
    if (const json::JsonValue* base = o.find("base")) c.base = cl_from_json(*base);
    if (const json::JsonValue* units = o.find("units"); units != nullptr && units->type() == json::JsonType::Array) {
        for (const json::JsonValue& u : units->as_array()) {
            Unit unit;
            unit.source = get_str(u, "source");
            unit.object = get_str(u, "object");
            unit.pch_create = get_bool(u, "pch_create");
            if (const json::JsonValue* cl = u.find("cl")) unit.cl = cl_from_json(*cl);
            c.units.push_back(std::move(unit));
        }
    }
    if (const json::JsonValue* l = o.find("link")) {
        c.link.debug = get_bool(*l, "debug");
        c.link.flto = get_bool(*l, "flto");
        c.link.opt_ref = get_bool(*l, "opt_ref");
        c.link.opt_icf = get_bool(*l, "opt_icf");
        c.link.dependencies = get_strs(*l, "dependencies");
        c.link.library_dirs = get_strs(*l, "library_dirs");
        c.link.ignored_libraries = get_strs(*l, "ignored_libraries");
        c.link.ignore_all_default_libraries = get_bool(*l, "ignore_all");
        c.link.subsystem = get_str(*l, "subsystem");
        c.link.entry = get_str(*l, "entry");
        c.link.options = get_strs(*l, "options");
    }
    c.headers = get_strs(o, "headers");
    if (const json::JsonValue* py = o.find("python_sources"); py != nullptr && py->type() == json::JsonType::Array) {
        for (const json::JsonValue& pair : py->as_array()) {
            if (pair.type() == json::JsonType::Array && pair.as_array().size() == 2) {
                c.python_sources.emplace_back(pair.as_array()[0].as_string(), pair.as_array()[1].as_string());
            }
        }
    }
    c.debug_dir = get_str(o, "debug_dir");
    c.debug_args = get_str(o, "debug_args");
    c.debug_env = get_strs(o, "debug_env");
    c.include_path = get_strs(o, "include_path");
    c.library_path = get_strs(o, "library_path");
    c.executable_path = get_strs(o, "executable_path");
    c.game_config = get_str(o, "game_config");
    c.gdk_edition = get_str(o, "gdk_edition");
    c.regen_argv = get_strs(o, "regen_argv");
    c.regen_dir = get_str(o, "regen_dir");
    return c;
}

std::string render_vcxproj(const std::string& name, const std::vector<Configuration>& configs, std::string* stamp) {
    std::ostringstream out;
    out << "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n";
    // An XML comment may not contain "--".
    out << "<!-- Generated by natpy: natpy rewrites this file, edit the natpy build instead. -->\n";
    out << "<Project DefaultTargets=\"Build\" xmlns=\"http://schemas.microsoft.com/developer/msbuild/2003\">\n";
    out << "  <ItemGroup Label=\"ProjectConfigurations\">\n";
    for (const Configuration& c : configs) {
        out << "    <ProjectConfiguration Include=\"" << value(c.name) << "|" << c.platform << "\">\n";
        element(out, 6, "Configuration", value(c.name));
        element(out, 6, "Platform", c.platform);
        out << "    </ProjectConfiguration>\n";
    }
    out << "  </ItemGroup>\n";
    out << "  <PropertyGroup Label=\"Globals\">\n";
    element(out, 4, "ProjectGuid", stable_guid("project:" + name));
    element(out, 4, "Keyword", "Win32Proj");
    element(out, 4, "RootNamespace", value(name));
    element(out, 4, "ProjectName", value(name));
    element(out, 4, "WindowsTargetPlatformVersion", "10.0");
    element(out, 4, "PreferredToolArchitecture", "x64");
    element(out, 4, "NatPyProjectStamp", "@NATPY_STAMP@");
    out << "  </PropertyGroup>\n";
    for (const Configuration& c : configs) {
        if (c.gdk_edition.empty()) continue;
        out << "  <PropertyGroup Condition=\"" << xml_escape(condition(c)) << "\">\n";
        element(out, 4, "XdkEditionTarget", value(c.gdk_edition));
        out << "  </PropertyGroup>\n";
    }
    out << "  <Import Project=\"$(VCTargetsPath)\\Microsoft.Cpp.Default.props\" />\n";
    for (const Configuration& c : configs) {
        out << "  <PropertyGroup Condition=\"" << xml_escape(condition(c)) << "\" Label=\"Configuration\">\n";
        element(out, 4, "ConfigurationType", c.configuration_type);
        element(out, 4, "PlatformToolset", c.toolset);
        element(out, 4, "UseDebugLibraries", "false");
        element(out, 4, "CharacterSet", "NotSet");
        element(out, 4, "WholeProgramOptimization", c.base.flto ? "true" : "false");
        if (c.base.asan) element(out, 4, "EnableASAN", "true");
        out << "  </PropertyGroup>\n";
    }
    out << "  <Import Project=\"$(VCTargetsPath)\\Microsoft.Cpp.props\" />\n";
    out << "  <ImportGroup Label=\"PropertySheets\">\n";
    out << "    <Import Project=\"$(UserRootDir)\\Microsoft.Cpp.$(Platform).user.props\" "
           "Condition=\"exists('$(UserRootDir)\\Microsoft.Cpp.$(Platform).user.props')\" Label=\"LocalAppDataPlatform\" />\n";
    out << "  </ImportGroup>\n";
    for (const Configuration& c : configs) {
        const fs::path output(c.output);
        out << "  <PropertyGroup Condition=\"" << xml_escape(condition(c)) << "\">\n";
        element(out, 4, "OutDir", value(windows_path(output.parent_path().string()) + "\\"));
        element(out, 4, "IntDir", value(windows_path(c.int_dir)));
        element(out, 4, "TargetName", value(output.stem().string()));
        element(out, 4, "TargetExt", value(output.extension().string()));
        element(out, 4, "LinkIncremental", edit_and_continue(c) ? "true" : "false");
        if (!c.include_path.empty()) element(out, 4, "IncludePath", path_list(c.include_path, "$(IncludePath)"));
        if (!c.library_path.empty()) element(out, 4, "LibraryPath", path_list(c.library_path, "$(LibraryPath)"));
        if (!c.executable_path.empty()) {
            element(out, 4, "ExecutablePath", path_list(c.executable_path, "$(ExecutablePath)"));
        }
        if (local_debugger(c.platform)) {
            element(out, 4, "DebuggerFlavor", "WindowsLocalDebugger");
            if (!c.debug_dir.empty()) element(out, 4, "LocalDebuggerWorkingDirectory", value(windows_path(c.debug_dir)));
            if (!c.debug_args.empty()) element(out, 4, "LocalDebuggerCommandArguments", value(c.debug_args));
            if (!c.debug_env.empty()) {
                std::string env;
                for (const std::string& entry : c.debug_env) env += entry + "\n";
                element(out, 4, "LocalDebuggerEnvironment", value(env));
            }
        }
        if (!c.regen_argv.empty()) {
            element(out, 4, "NatPyRegenCommand", value(regen_command(c)));
            element(out, 4, "NatPyRegenDirectory", value(windows_path(c.regen_dir)));
        }
        out << "  </PropertyGroup>\n";
    }
    for (const Configuration& c : configs) {
        out << "  <ItemDefinitionGroup Condition=\"" << xml_escape(condition(c)) << "\">\n";
        out << "    <ClCompile>\n";
        render_cl(out, 6, c, c.base, nullptr);
        out << "    </ClCompile>\n";
        render_link(out, c);
        out << "  </ItemDefinitionGroup>\n";
    }
    for (const Configuration& c : configs) {
        out << "  <ItemGroup Condition=\"" << xml_escape(condition(c)) << "\">\n";
        for (const Unit& unit : c.units) {
            out << "    <ClCompile Include=\"" << value(windows_path(unit.source)) << "\">\n";
            element(out, 6, "ObjectFileName", "$(IntDir)" + value(windows_path(unit.object)));
            if (unit.pch_create) {
                element(out, 6, "PrecompiledHeader", "Create");
            } else {
                render_cl(out, 6, c, unit.cl, &c.base);
            }
            out << "    </ClCompile>\n";
        }
        for (const std::string& header : c.headers) {
            out << "    <ClInclude Include=\"" << value(windows_path(header)) << "\" />\n";
        }
        if (!c.game_config.empty()) {
            out << "    <MGCCompile Include=\"" << value(windows_path(c.game_config)) << "\" />\n";
        }
        out << "  </ItemGroup>\n";
    }
    std::set<std::string> python;
    for (const Configuration& c : configs) {
        for (const auto& [path, rel] : c.python_sources) python.insert(windows_path(path));
    }
    if (!python.empty()) {
        out << "  <ItemGroup>\n";
        for (const std::string& path : python) out << "    <None Include=\"" << value(path) << "\" />\n";
        out << "  </ItemGroup>\n";
    }
    out << "  <Import Project=\"$(VCTargetsPath)\\Microsoft.Cpp.targets\" />\n";
    // Regeneration (visual-studio.md §6): natpy runs before every build of a configuration and decides by content
    // what changed; a project whose own text changed has to be reloaded before it can build what it now lists.
    out << "  <Target Name=\"NatPyRegenerate\" BeforeTargets=\"PrepareForBuild\" "
           "Condition=\"'$(NatPyRegenCommand)' != ''\">\n";
    out << "    <Exec Command=\"$(NatPyRegenCommand)\" WorkingDirectory=\"$(NatPyRegenDirectory)\" />\n";
    out << "    <ReadLinesFromFile File=\"$(MSBuildThisFileDirectory)natpy\\project.stamp\">\n";
    out << "      <Output TaskParameter=\"Lines\" PropertyName=\"NatPyCurrentStamp\" />\n";
    out << "    </ReadLinesFromFile>\n";
    out << "    <Error Condition=\"'$(NatPyCurrentStamp)' != '$(NatPyProjectStamp)'\" Text=\"natpy regenerated this "
           "project (modules were added or removed, or the build settings changed): reload it and build again.\" />\n";
    out << "  </Target>\n";
    out << "</Project>\n";

    std::string text = out.str();
    const std::string computed = hex(fnv1a64(text), 16);
    text.replace(text.find("@NATPY_STAMP@"), 13, computed);
    if (stamp != nullptr) *stamp = computed;
    return text;
}

std::string render_filters(const std::vector<Configuration>& configs) {
    // Filter path -> items; every directory on the way is a filter of its own.
    std::set<std::string> filters;
    std::vector<std::tuple<std::string, std::string, std::string>> items;   // kind, path, filter
    auto add_filter = [&](const std::string& filter) {
        fs::path p;
        for (const fs::path& part : fs::path(filter)) {
            p /= part;
            filters.insert(windows_path(p.string()));
        }
    };
    const bool several = configs.size() > 1;
    for (const Configuration& c : configs) {
        const std::string root = several ? "Generated C++\\" + c.name : "Generated C++";
        for (const Unit& unit : c.units) {
            std::string filter = root;
            const std::string rel = generated_relative(c, unit.source);
            const std::string parent = fs::path(rel).parent_path().string();
            if (fs::path(unit.source).lexically_relative(c.generated_root).string().rfind("..", 0) == 0) {
                filter = several ? "Native Sources\\" + c.name : "Native Sources";
            } else if (!parent.empty()) {
                filter += "\\" + windows_path(parent);
            }
            add_filter(filter);
            items.emplace_back("ClCompile", windows_path(unit.source), filter);
        }
        for (const std::string& header : c.headers) {
            std::string filter = root;
            const std::string parent = fs::path(generated_relative(c, header)).parent_path().string();
            if (!parent.empty()) filter += "\\" + windows_path(parent);
            add_filter(filter);
            items.emplace_back("ClInclude", windows_path(header), filter);
        }
    }
    std::map<std::string, std::string> python;
    for (const Configuration& c : configs) {
        for (const auto& [path, rel] : c.python_sources) {
            std::string filter = "Python";
            const std::string parent = fs::path(rel).parent_path().string();
            if (!parent.empty()) filter += "\\" + windows_path(parent);
            python.emplace(windows_path(path), filter);
        }
    }
    for (const auto& [path, filter] : python) {
        add_filter(filter);
        items.emplace_back("None", path, filter);
    }

    std::ostringstream out;
    out << "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n";
    out << "<Project ToolsVersion=\"4.0\" xmlns=\"http://schemas.microsoft.com/developer/msbuild/2003\">\n";
    out << "  <ItemGroup>\n";
    for (const std::string& filter : filters) {
        out << "    <Filter Include=\"" << value(filter) << "\">\n";
        element(out, 6, "UniqueIdentifier", stable_guid("filter:" + filter));
        out << "    </Filter>\n";
    }
    out << "  </ItemGroup>\n";
    out << "  <ItemGroup>\n";
    for (const auto& [kind, path, filter] : items) {
        out << "    <" << kind << " Include=\"" << value(path) << "\">\n";
        element(out, 6, "Filter", value(filter));
        out << "    </" << kind << ">\n";
    }
    out << "  </ItemGroup>\n";
    out << "</Project>\n";
    return out.str();
}

std::string render_solution(const std::string& name, const std::vector<Configuration>& configs) {
    const std::string guid = stable_guid("project:" + name);
    std::ostringstream out;
    out << "\xEF\xBB\xBF\r\n";
    out << "Microsoft Visual Studio Solution File, Format Version 12.00\r\n";
    out << "# Visual Studio Version 17\r\n";
    out << "VisualStudioVersion = 17.0.31903.59\r\n";
    out << "MinimumVisualStudioVersion = 10.0.40219.1\r\n";
    out << "Project(\"{8BC9CEB8-8B4A-11D0-8D11-00A0C91BC942}\") = \"" << name << "\", \"" << name << ".vcxproj\", \""
        << guid << "\"\r\n";
    out << "EndProject\r\n";
    out << "Global\r\n";
    out << "\tGlobalSection(SolutionConfigurationPlatforms) = preSolution\r\n";
    for (const Configuration& c : configs) {
        out << "\t\t" << c.name << "|" << c.platform << " = " << c.name << "|" << c.platform << "\r\n";
    }
    out << "\tEndGlobalSection\r\n";
    out << "\tGlobalSection(ProjectConfigurationPlatforms) = postSolution\r\n";
    for (const Configuration& c : configs) {
        const std::string pair = c.name + "|" + c.platform;
        out << "\t\t" << guid << "." << pair << ".ActiveCfg = " << pair << "\r\n";
        out << "\t\t" << guid << "." << pair << ".Build.0 = " << pair << "\r\n";
    }
    out << "\tEndGlobalSection\r\n";
    out << "\tGlobalSection(SolutionProperties) = preSolution\r\n";
    out << "\t\tHideSolutionNode = FALSE\r\n";
    out << "\tEndGlobalSection\r\n";
    out << "EndGlobal\r\n";
    return out.str();
}

std::string render_project_dir(const std::string& dir, const std::string& name, const std::vector<std::string>& keep) {
    const fs::path records = fs::path(dir) / "natpy";
    std::vector<Configuration> configs;
    std::vector<fs::path> stale;
    std::error_code ec;
    for (const fs::directory_entry& entry : fs::directory_iterator(records, ec)) {
        if (entry.path().extension() != ".json") continue;
        std::stringstream text;
        {
            std::ifstream in(entry.path(), std::ios::binary);
            text << in.rdbuf();
        }
        std::optional<Configuration> config = from_json(text.str());
        const bool kept = config.has_value() &&
                          (keep.empty() || std::find(keep.begin(), keep.end(), config->name) != keep.end());
        if (kept) {
            configs.push_back(std::move(*config));
        } else {
            stale.push_back(entry.path());
        }
    }
    if (ec) return "cannot read " + records.string() + ": " + ec.message();
    // Removed once the directory is no longer being iterated: Windows refuses to delete an entry of an open listing.
    for (const fs::path& path : stale) {
        std::error_code removed;
        fs::remove(path, removed);
        if (removed) return "cannot remove " + path.string() + ": " + removed.message();
    }
    if (configs.empty()) return "no configuration is recorded in " + records.string();
    std::sort(configs.begin(), configs.end(),
              [](const Configuration& a, const Configuration& b) { return a.name < b.name; });
    try {
        std::string stamp;
        codegen::write_if_changed((fs::path(dir) / (name + ".vcxproj")).string(), render_vcxproj(name, configs, &stamp));
        codegen::write_if_changed((fs::path(dir) / (name + ".vcxproj.filters")).string(), render_filters(configs));
        codegen::write_if_changed((fs::path(dir) / (name + ".sln")).string(), render_solution(name, configs));
        codegen::write_if_changed((records / "project.stamp").string(), stamp + "\n");
    } catch (const std::exception& e) {
        return std::string("cannot write the Visual Studio project: ") + e.what();
    }
    return {};
}

std::string write_project(const std::string& dir, const std::string& name, const Configuration& config) {
    const fs::path records = fs::path(dir) / "natpy";
    try {
        codegen::write_if_changed((records / (config.name + ".json")).string(), to_json(config));
    } catch (const std::exception& e) {
        return std::string("cannot record the configuration: ") + e.what();
    }
    return render_project_dir(dir, name, {});
}

}  // namespace natpy::backend::vs
