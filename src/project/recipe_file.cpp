// recipe_file.cpp -- see recipe_file.h.

#include "recipe_file.h"

#include <cstdio>
#include <string_view>

namespace natpy::project {

namespace {

bool bare_key(std::string_view key) {
    if (key.empty()) return false;
    for (const char c : key) {
        const bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (!ok) return false;
    }
    return true;
}

std::string key_text(const std::string& key) { return bare_key(key) ? key : toml_quote(key); }

void write_string(std::string& out, std::string_view key, const std::string& value) {
    out += std::string(key) + " = " + toml_quote(value) + "\n";
}

// One element per line, so a diagnostic about an element points at it.
void write_list(std::string& out, std::string_view key, const std::vector<std::string>& items) {
    if (items.empty()) return;
    out += std::string(key) + " = [\n";
    for (const std::string& item : items) out += "    " + toml_quote(item) + ",\n";
    out += "]\n";
}

std::vector<std::string> values_of(const std::vector<Text>& texts) {
    std::vector<std::string> out;
    for (const Text& text : texts) out.push_back(text.value);
    return out;
}

void write_setting(std::string& out, std::string_view key, const Setting<std::string>& setting) {
    if (setting.has()) write_string(out, key, *setting.value);
}

// The keys that are not tables, in the order of the recipe allowlist.
void write_plain_key(std::string& out, std::string_view key, const BuildSettings& s) {
    if (key == "target") {
        write_setting(out, key, s.target);
    } else if (key == "windows-toolchain") {
        write_setting(out, key, s.windows_toolchain);
    } else if (key == "cxx") {
        write_setting(out, key, s.cxx);
    } else if (key == "cc") {
        write_setting(out, key, s.cc);
    } else if (key == "ar") {
        write_setting(out, key, s.ar);
    } else if (key == "section-gc") {
        if (s.section_gc.has()) out += std::string(key) + " = " + (*s.section_gc.value ? "true" : "false") + "\n";
    } else if (key == "lto-cache") {
        if (s.lto_cache.has() && s.lto_cache.value->off) out += std::string(key) + " = false\n";
    } else if (key == "include-dirs") {
        write_list(out, key, values_of(s.include_dirs));
    } else if (key == "cflags") {
        write_list(out, key, values_of(s.cflags));
    } else if (key == "cxxflags") {
        write_list(out, key, values_of(s.cxxflags));
    } else if (key == "ccflags") {
        write_list(out, key, values_of(s.ccflags));
    } else if (key == "objcflags") {
        write_list(out, key, values_of(s.objcflags));
    } else if (key == "ldflags") {
        write_list(out, key, values_of(s.ldflags));
    } else if (key == "binary-ldflags") {
        write_list(out, key, values_of(s.binary_ldflags));
    } else if (key == "env-script") {
        if (s.env_script.has()) write_list(out, key, values_of(*s.env_script.value));
    } else if (key == "vcvars") {
        write_setting(out, key, s.vcvars);
    }
}

}  // namespace

std::string toml_quote(const std::string& text) {
    std::string out = "\"";
    for (const char c : text) {
        const auto byte = static_cast<unsigned char>(c);
        switch (c) {
            case '"':
                out += "\\\"";
                break;
            case '\\':
                out += "\\\\";
                break;
            case '\b':
                out += "\\b";
                break;
            case '\t':
                out += "\\t";
                break;
            case '\n':
                out += "\\n";
                break;
            case '\f':
                out += "\\f";
                break;
            case '\r':
                out += "\\r";
                break;
            default:
                if (byte < 0x20 || byte == 0x7F) {
                    char escape[8];
                    std::snprintf(escape, sizeof escape, "\\u%04X", static_cast<unsigned>(byte));
                    out += escape;
                } else {
                    out += c;   // UTF-8 passes through: TOML strings are Unicode
                }
        }
    }
    return out + "\"";
}

std::string render_recipe_file(const RecipeFileHeader& header, const std::vector<PublishedRecipe>& recipes) {
    std::string out = "# Written by natpy for the recipes of " + header.dist + "; a consumer reads it, nobody edits it.\n";
    out += "[natpy-recipes]\n";
    out += "schema-version = " + std::to_string(kRecipeFileSchema) + "\n";
    write_string(out, "dist", header.dist);
    write_string(out, "version", header.version);
    write_string(out, "natpy-version", header.natpy_version);

    for (const PublishedRecipe& recipe : recipes) {
        const BuildSettings& s = recipe.settings;
        out += "\n# " + recipe.name + ", flattened from:";
        for (std::size_t i = 0; i < recipe.chain.size(); ++i) out += (i == 0 ? " " : ", ") + recipe.chain[i];
        if (!recipe.inherits.empty()) out += "; inherits " + recipe.inherits;
        out += "\n[recipes." + key_text(recipe.name) + "]\n";
        if (!recipe.inherits.empty()) write_string(out, "inherits", recipe.inherits);
        for (const std::string_view key : recipe_file_keys()) write_plain_key(out, key, s);
        // Tables last: a key after a sub-table header would belong to the sub-table.
        if (!s.defines.empty()) {
            out += "\n[recipes." + key_text(recipe.name) + ".defines]\n";
            for (const DefineEntry& define : s.defines) {
                out += key_text(define.name) + " = ";
                switch (define.kind) {
                    case DefineEntry::Kind::Value:
                        out += toml_quote(define.value.value);
                        break;
                    case DefineEntry::Kind::Defined:
                        out += "true";
                        break;
                    case DefineEntry::Kind::Removed:
                        out += "false";
                        break;
                }
                out += "\n";
            }
        }
        if (!s.env.empty()) {
            out += "\n[recipes." + key_text(recipe.name) + ".env]\n";
            for (const NamedText& named : s.env) out += key_text(named.name) + " = " + toml_quote(named.value.value) + "\n";
        }
    }
    return out;
}

}  // namespace natpy::project
