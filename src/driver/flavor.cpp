#include "flavor.h"

#include <algorithm>
#include <cstdlib>
#include <regex>
#include <sstream>

#include "../backend/process.h"
#include "json_member.h"

namespace natpy::driver {

namespace {

// The first number after `needle`, or 0.
int major_after(const std::string& text, const std::string& needle) {
    const size_t at = std::min(text.find(needle), text.size());
    return std::atoi(text.c_str() + std::min(text.find_first_of("0123456789", at), text.size()));
}

}  // namespace

int parse_msvc_banner_version(const std::string& banner) {
    // The token starts at a digit that does not continue a longer number or dotted name.
    static const std::regex version(R"((?:^|[^0-9.])([0-9]{1,4})\.([0-9]{1,4})\.[0-9])");
    std::smatch match;
    if (!std::regex_search(banner, match, version)) return 0;
    return std::atoi(match[1].str().c_str()) * 100 + std::atoi(match[2].str().c_str());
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
#if defined(__EMSCRIPTEN__)
    return "web-wasm32";
#elif defined(__x86_64__)
    return "linux-x86_64";
#elif defined(__aarch64__)
    return "linux-arm64";
#else
#error "natpy names a Linux host triple for x86_64 and arm64 only (library-bundles.md section 3)"
#endif
#endif
}

ToolchainIdentity parse_version_banner(const std::string& banner) {
    auto names = [&](const char* word) { return banner.find(word) != std::string::npos; };
    if (names("Apple clang")) return {"apple-clang", major_after(banner, "version")};
    if (names("clang")) return {"clang", major_after(banner, "version")};
    if (names("g++") || names("gcc")) return {"gcc", major_after(banner, ")")};
    return {};
}

int parse_msvc_compatibility_version(const std::string& listing) {
    const std::string flag = "-fms-compatibility-version=";
    const size_t at = listing.find(flag);
    return at == std::string::npos ? 0 : parse_msvc_banner_version(listing.substr(at + flag.size()));
}

ToolchainIdentity detect_toolchain_identity(const backend::ResolvedToolchain& rt) {
    backend::ProcessOptions quiet;
    if (rt.compiler_type == backend::CompilerType::MSVC) {
        // `cl` prints its banner to stderr in the language of the system.
        return {"msvc", parse_msvc_banner_version(backend::run_process({rt.cxx_path}, quiet).output)};
    }
    ToolchainIdentity id = parse_version_banner(backend::run_process({rt.cxx_path, "--version"}, quiet).output);
    if (rt.msvc_target) {
        id.msvc_stl = parse_msvc_compatibility_version(
            backend::run_process({rt.cxx_path, backend::kClangMsvcTarget, "-###", "-c", "-x", "c++", "NUL"}, quiet)
                .output);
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
    out << "{\"toolchain\": " << frontend::json::json_quote(compat.toolchain.family) << ", \"toolchain_major\": "
        << compat.toolchain.major;
    // Only a clang-cl bundle names its STL, so every other manifest stays as it always was.
    if (compat.toolchain.msvc_stl != 0) out << ", \"msvc_stl\": " << compat.toolchain.msvc_stl;
    out << ", \"lto\": " << (compat.lto ? "true" : "false") << ", \"sanitizers\": [";
    for (size_t i = 0; i < compat.sanitizers.size(); ++i) {
        out << (i ? ", " : "") << frontend::json::json_quote(compat.sanitizers[i]);
    }
    out << "], \"std\": " << frontend::json::json_quote(compat.std_version) << ", \"crt\": " << frontend::json::json_quote(compat.crt);
    // Only a shared bundle names its linkage, so a static bundle's manifest stays as it always was.
    if (compat.shared) out << ", \"linkage\": \"shared\"";
    out << "}";
    return out.str();
}

std::string traits_to_json(const BundleTraits& traits) {
    std::ostringstream out;
    out << "{\"opt\": " << frontend::json::json_quote(traits.opt) << ", \"g\": " << (traits.debug ? "true" : "false")
        << ", \"refcount_opt\": " << (traits.refcount_opt ? "true" : "false")
        << ", \"line_directives\": " << (traits.line_directives ? "true" : "false") << "}";
    return out.str();
}

BundleCompat compat_from_json(const frontend::json::JsonValue& value) {
    BundleCompat compat;
    compat.toolchain.family = string_member(value, "toolchain");
    compat.toolchain.major = static_cast<int>(member(value, "toolchain_major").as_int());
    compat.toolchain.msvc_stl = static_cast<int>(member(value, "msvc_stl").as_int());
    compat.lto = member(value, "lto").as_bool();
    compat.sanitizers = string_list(value, "sanitizers");
    std::sort(compat.sanitizers.begin(), compat.sanitizers.end());
    compat.std_version = string_member(value, "std");
    compat.crt = string_member(value, "crt");
    compat.shared = string_member(value, "linkage") == "shared";
    return compat;
}

BundleTraits traits_from_json(const frontend::json::JsonValue& value) {
    return {string_member(value, "opt"), member(value, "g").as_bool(), member(value, "refcount_opt").as_bool(),
            member(value, "line_directives").as_bool()};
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
