#include "flavor.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <sstream>

#if defined(_WIN32)
#define NATPY_POPEN _popen
#define NATPY_PCLOSE _pclose
#else
#define NATPY_POPEN popen
#define NATPY_PCLOSE pclose
#endif

namespace natpy::driver {

namespace {

std::string json_string(const std::string& s) {
    std::string out = "\"";
    for (char c : s) {
        if (c == '"' || c == '\\') out += '\\';
        out += c;
    }
    out += '"';
    return out;
}

std::string quote_for_shell(const std::string& s) { return "\"" + s + "\""; }

std::string capture_output(const std::string& command) {
    std::string out;
    FILE* pipe = NATPY_POPEN(command.c_str(), "r");
    if (pipe == nullptr) return out;
    std::array<char, 256> buf{};
    while (std::fgets(buf.data(), static_cast<int>(buf.size()), pipe) != nullptr) out += buf.data();
    NATPY_PCLOSE(pipe);
    return out;
}

// First run of digits after `needle`, or 0.
int major_after(const std::string& text, const std::string& needle) {
    const size_t at = text.find(needle);
    if (at == std::string::npos) return 0;
    size_t i = at + needle.size();
    while (i < text.size() && !std::isdigit(static_cast<unsigned char>(text[i]))) ++i;
    return i < text.size() ? std::atoi(text.c_str() + i) : 0;
}

}  // namespace

int parse_msvc_banner_version(const std::string& banner) {
    auto is_digit = [&](size_t i) { return i < banner.size() && std::isdigit(static_cast<unsigned char>(banner[i])); };
    auto digits_end = [&](size_t i) {
        while (is_digit(i)) ++i;
        return i;
    };
    for (size_t i = 0; i < banner.size(); ++i) {
        // A version token starts at a digit that does not continue a longer number or dotted name.
        if (!is_digit(i) || (i > 0 && (is_digit(i - 1) || banner[i - 1] == '.'))) continue;
        const size_t major_end = digits_end(i);
        if (major_end >= banner.size() || banner[major_end] != '.' || !is_digit(major_end + 1)) continue;
        const size_t minor_end = digits_end(major_end + 1);
        if (minor_end >= banner.size() || banner[minor_end] != '.' || !is_digit(minor_end + 1)) continue;
        return std::atoi(banner.c_str() + i) * 100 + std::atoi(banner.c_str() + major_end + 1);
    }
    return 0;
}

std::string sanitizer_token(const std::string& sanitizer) {
    if (sanitizer == "address") return "asan";
    if (sanitizer == "undefined") return "ubsan";
    if (sanitizer == "thread") return "tsan";
    return sanitizer;
}

std::filesystem::path library_bundle_dir(const cli::Config& config) {
    return std::filesystem::path(config.output.empty() ? "." : config.output) /
           (config.lib_name + "-" + config.lib_version + "+" + flavor_id(config) + ".natpylib");
}

std::string flavor_id(const cli::Config& config) {
    std::string id = "o" + config.optimize;
    if (config.flto) id += "-lto";
    std::vector<std::string> tokens;
    for (const std::string& s : config.sanitizers) tokens.push_back(sanitizer_token(s));
    std::sort(tokens.begin(), tokens.end());
    for (const std::string& t : tokens) id += "-" + t;
    if (config.linkage == "shared") id += "-shared";
    return id;
}

std::string host_triple(backend::WindowsToolchain windows_toolchain) {
#if defined(__APPLE__)
    (void)windows_toolchain;
    return "macos-universal";
#elif defined(_WIN32)
    switch (windows_toolchain) {
        case backend::WindowsToolchain::Msvc:
            return "windows-x86_64-msvc";
        case backend::WindowsToolchain::ClangCl:
            return "windows-x86_64-clangcl";
        case backend::WindowsToolchain::Mingw:
            break;
    }
    return "windows-x86_64-gnu";
#else
    (void)windows_toolchain;
#if defined(__x86_64__)
    return "linux-x86_64";
#elif defined(__aarch64__)
    return "linux-arm64";
#else
#error "natpy names a Linux host triple for x86_64 and arm64 only (library-bundles.md section 3)"
#endif
#endif
}

ToolchainIdentity detect_toolchain_identity(const backend::ResolvedToolchain& rt) {
    const std::string& cxx_path = rt.cxx_path;
    ToolchainIdentity id;
    if (rt.compiler_type == backend::CompilerType::MSVC) {
        // `cl` prints its banner to stderr in the language of the system; the version is read from it without
        // relying on that language (parse_msvc_banner_version).
        id.family = "msvc";
        if (cxx_path.empty()) return id;
        std::string command = quote_for_shell(cxx_path) + " 2>&1";
#if defined(_WIN32)
        command = "\"" + command + "\"";  // cmd.exe /c strips one outer quote pair
#endif
        id.major = parse_msvc_banner_version(capture_output(command));
        return id;
    }
    if (cxx_path.empty()) return id;
    std::string command = quote_for_shell(cxx_path) + " --version 2>&1";
#if defined(_WIN32)
    command = "\"" + command + "\"";  // cmd.exe /c strips one outer quote pair
#endif
    const std::string text = capture_output(command);
    if (text.find("Apple clang") != std::string::npos) {
        id.family = "apple-clang";
        id.major = major_after(text, "version");
    } else if (text.find("clang") != std::string::npos) {
        id.family = "clang";
        id.major = major_after(text, "version");
    } else if (text.find("g++") != std::string::npos || text.find("gcc") != std::string::npos) {
        id.family = "gcc";
        id.major = major_after(text, ")");
    }
    if (rt.msvc_target) {
        // The driver lists (`-###`, running nothing) the cc1 command it would run, which names the MSVC version of
        // the Visual Studio whose STL it found (`-fms-compatibility-version=19.51.36257`).
        std::string probe = quote_for_shell(cxx_path) + " " + backend::kClangMsvcTarget + " -### -c -x c++ NUL 2>&1";
#if defined(_WIN32)
        probe = "\"" + probe + "\"";  // cmd.exe /c strips one outer quote pair
#endif
        const std::string listing = capture_output(probe);
        const std::string needle = "-fms-compatibility-version=";
        if (const size_t at = listing.find(needle); at != std::string::npos) {
            id.msvc_stl = parse_msvc_banner_version(listing.substr(at + needle.size()));
        }
    }
    return id;
}

BundleCompat compat_from_config(const cli::Config& config, const ToolchainIdentity& toolchain, bool msvc_abi) {
    BundleCompat compat;
    compat.toolchain = toolchain;
    compat.lto = config.flto;
    compat.sanitizers = config.sanitizers;
    std::sort(compat.sanitizers.begin(), compat.sanitizers.end());
    compat.std_version = "c++20";
    compat.crt = msvc_abi ? "md" : "";
    compat.shared = config.linkage == "shared";
    return compat;
}

BundleTraits traits_from_config(const cli::Config& config) {
    BundleTraits traits;
    traits.opt = config.optimize;
    traits.debug = config.debug;
    traits.refcount_opt = config.refcount_opt;
    traits.line_directives = !config.no_line_directives;
    return traits;
}

std::string compat_to_json(const BundleCompat& compat) {
    std::ostringstream out;
    out << "{\"toolchain\": " << json_string(compat.toolchain.family) << ", \"toolchain_major\": "
        << compat.toolchain.major;
    // Only a clang-cl bundle names its STL, so every other manifest stays as it always was.
    if (compat.toolchain.msvc_stl != 0) out << ", \"msvc_stl\": " << compat.toolchain.msvc_stl;
    out << ", \"lto\": " << (compat.lto ? "true" : "false") << ", \"sanitizers\": [";
    for (size_t i = 0; i < compat.sanitizers.size(); ++i) {
        out << (i ? ", " : "") << json_string(compat.sanitizers[i]);
    }
    out << "], \"std\": " << json_string(compat.std_version) << ", \"crt\": " << json_string(compat.crt);
    // Only a shared bundle names its linkage, so a static bundle's manifest stays as it always was.
    if (compat.shared) out << ", \"linkage\": \"shared\"";
    out << "}";
    return out.str();
}

std::string traits_to_json(const BundleTraits& traits) {
    std::ostringstream out;
    out << "{\"opt\": " << json_string(traits.opt) << ", \"g\": " << (traits.debug ? "true" : "false")
        << ", \"refcount_opt\": " << (traits.refcount_opt ? "true" : "false")
        << ", \"line_directives\": " << (traits.line_directives ? "true" : "false") << "}";
    return out.str();
}

BundleCompat compat_from_json(const frontend::json::JsonValue* value) {
    BundleCompat compat;
    if (value == nullptr) return compat;
    if (const auto* v = value->find("toolchain")) compat.toolchain.family = v->as_string();
    if (const auto* v = value->find("toolchain_major")) compat.toolchain.major = static_cast<int>(v->as_int());
    if (const auto* v = value->find("msvc_stl")) compat.toolchain.msvc_stl = static_cast<int>(v->as_int());
    if (const auto* v = value->find("lto")) compat.lto = v->as_bool();
    if (const auto* v = value->find("sanitizers")) {
        for (const auto& s : v->as_array()) compat.sanitizers.push_back(s.as_string());
        std::sort(compat.sanitizers.begin(), compat.sanitizers.end());
    }
    if (const auto* v = value->find("std")) compat.std_version = v->as_string();
    if (const auto* v = value->find("crt")) compat.crt = v->as_string();
    if (const auto* v = value->find("linkage")) compat.shared = v->as_string() == "shared";
    return compat;
}

BundleTraits traits_from_json(const frontend::json::JsonValue* value) {
    BundleTraits traits;
    if (value == nullptr) return traits;
    if (const auto* v = value->find("opt")) traits.opt = v->as_string();
    if (const auto* v = value->find("g")) traits.debug = v->as_bool();
    if (const auto* v = value->find("refcount_opt")) traits.refcount_opt = v->as_bool();
    if (const auto* v = value->find("line_directives")) traits.line_directives = v->as_bool();
    return traits;
}

std::optional<std::string> compat_mismatch(const BundleCompat& bundle, const BundleCompat& consumer) {
    if (bundle.shared != consumer.shared) {
        return bundle.shared ? std::string("compat.linkage: the bundle is a shared library but this build links "
                                           "statically (build with --linkage shared, or use a static flavor)")
                             : std::string("compat.linkage: the bundle is static but this build links shared "
                                           "libraries (every bundle of a link has the build's linkage)");
    }
    if (bundle.lto && !bundle.shared) {
        if (!consumer.lto) {
            return "compat.lto: the bundle is compiled with LTO (bitcode archive) but this build has no -flto";
        }
        if (bundle.toolchain.family != consumer.toolchain.family ||
            (bundle.toolchain.major != 0 && consumer.toolchain.major != 0 &&
             bundle.toolchain.major != consumer.toolchain.major)) {
            return "compat.toolchain: the bundle's LTO bitcode was produced by " + bundle.toolchain.family + " " +
                   std::to_string(bundle.toolchain.major) + " but this build uses " + consumer.toolchain.family + " " +
                   std::to_string(consumer.toolchain.major);
        }
    }
    if (bundle.sanitizers != consumer.sanitizers) {
        auto join = [](const std::vector<std::string>& v) {
            std::string s;
            for (size_t i = 0; i < v.size(); ++i) s += (i ? "," : "") + v[i];
            return s.empty() ? std::string("none") : s;
        };
        return "compat.sanitizers: the bundle uses {" + join(bundle.sanitizers) + "} but this build uses {" +
               join(consumer.sanitizers) + "}";
    }
    // MSVC objects built against newer STL headers reference helpers only the same or a newer toolset's
    // libraries define, so the consumer's toolset must not be older than the bundle's.
    if (bundle.toolchain.family == "msvc" && consumer.toolchain.family == "msvc" && bundle.toolchain.major != 0 &&
        consumer.toolchain.major != 0 && consumer.toolchain.major < bundle.toolchain.major) {
        return "compat.toolchain: the bundle was built with MSVC " + std::to_string(bundle.toolchain.major) +
               " but this build links MSVC " + std::to_string(consumer.toolchain.major) +
               " (use the same or a newer toolset)";
    }
    // The same rule for clang-cl, whose STL is the one of the Visual Studio its driver found.
    if (bundle.toolchain.msvc_stl != 0 && consumer.toolchain.msvc_stl != 0 &&
        consumer.toolchain.msvc_stl < bundle.toolchain.msvc_stl) {
        return "compat.toolchain: the bundle was built against the MSVC " + std::to_string(bundle.toolchain.msvc_stl) +
               " STL but this build uses the MSVC " + std::to_string(consumer.toolchain.msvc_stl) +
               " STL (use the same or a newer Visual Studio)";
    }
    if (!bundle.std_version.empty() && !consumer.std_version.empty() && bundle.std_version != consumer.std_version) {
        return "compat.std: the bundle is " + bundle.std_version + " but this build is " + consumer.std_version;
    }
    if (!bundle.crt.empty() && !consumer.crt.empty() && bundle.crt != consumer.crt) {
        return "compat.crt: the bundle links the " + bundle.crt + " runtime but this build links " + consumer.crt;
    }
    return std::nullopt;
}

}  // namespace natpy::driver
