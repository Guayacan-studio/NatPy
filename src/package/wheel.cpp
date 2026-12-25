// wheel.cpp -- see wheel.h.

#include "wheel.h"

#include <algorithm>
#include <set>
#include <system_error>

#include "../driver/atomic_file.h"
#include "sha256.h"
#include "zip_writer.h"

namespace natpy::package {

namespace {

// A path as UTF-8 for messages; never throws, unlike path::string() on Windows.
std::string display_path(const std::filesystem::path& path) {
    const std::u8string text = path.generic_u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

std::string join(const std::vector<std::string>& parts, std::string_view separator) {
    std::string out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i != 0) out += separator;
        out += parts[i];
    }
    return out;
}

std::vector<std::string> split(std::string_view text, char separator) {
    std::vector<std::string> parts;
    std::size_t start = 0;
    for (;;) {
        const std::size_t end = text.find(separator, start);
        if (end == std::string_view::npos) {
            parts.emplace_back(text.substr(start));
            return parts;
        }
        parts.emplace_back(text.substr(start, end - start));
        start = end + 1;
    }
}

// A header value is one line: a line break inside it would start a new header or end the header block. Breaks
// become spaces and the ends are trimmed.
std::string single_line(std::string_view text) {
    std::string out(text);
    for (char& c : out) {
        if (c == '\r' || c == '\n') c = ' ';
    }
    const std::size_t first = out.find_first_not_of(" \t");
    if (first == std::string::npos) return {};
    const std::size_t last = out.find_last_not_of(" \t");
    return out.substr(first, last - first + 1);
}

// CRLF and lone CR become LF, so a README checked out with Windows line endings gives the same METADATA.
std::string normalize_newlines(std::string_view text) {
    std::string out;
    out.reserve(text.size());
    for (std::size_t i = 0; i < text.size(); ++i) {
        if (text[i] == '\r') {
            out += '\n';
            if (text.substr(i + 1).starts_with('\n')) ++i;
        } else {
            out += text[i];
        }
    }
    return out;
}

// `Name <email>` as email.headerregistry.Address writes it: a display name holding an RFC 5322 special is quoted.
std::string format_address(const Person& person) {
    const std::string name = single_line(person.name);
    const std::string email = single_line(person.email);
    if (name.empty()) return email;
    std::string display = name;
    if (name.find_first_of("()<>@,:;.\\\"[]") != std::string::npos) {
        display = "\"";
        for (const char c : name) {
            if (c == '\\' || c == '"') display += '\\';
            display += c;
        }
        display += '"';
    }
    return display + " <" + email + ">";
}

// One field of RECORD: quoted like Python's csv module does when it holds a comma, a quote or a line break.
std::string csv_field(const std::string& text) {
    if (text.find_first_of(",\"\r\n") == std::string::npos) return text;
    std::string out = "\"";
    for (const char c : text) {
        if (c == '"') out += '"';
        out += c;
    }
    out += '"';
    return out;
}

// `py2.py3-none-any` is a set of tags; WHEEL lists them one per line (PEP 425 compressed tag sets).
std::vector<std::string> expand_tag(const std::string& tag) {
    const std::vector<std::string> parts = split(tag, '-');   // spec_problem checked that there are three
    std::vector<std::string> tags;
    for (const std::string& python : split(parts[0], '.')) {
        for (const std::string& abi : split(parts[1], '.')) {
            for (const std::string& platform : split(parts[2], '.')) {
                tags.push_back(python + "-" + abi + "-" + platform);
            }
        }
    }
    return tags;
}

// ---------------------------------------------------------------------------------------------------------------
// write_wheel helpers
// ---------------------------------------------------------------------------------------------------------------

// Why the metadata cannot name a wheel, or empty when it can.
std::string spec_problem(const WheelSpec& spec) {
    if (!is_valid_project_name(spec.metadata.name)) {
        return "'" + spec.metadata.name + "' is not a valid distribution name";
    }
    std::string version_error;
    const std::optional<Version> version = parse_version(spec.metadata.version, &version_error);
    if (!version.has_value()) return version_error;
    if (to_string(*version) != spec.metadata.version) {
        return "the version '" + spec.metadata.version + "' is not in canonical form ('" + to_string(*version) + "')";
    }
    const std::vector<std::string> tag_parts = split(spec.tag, '-');
    if (tag_parts.size() != 3 || std::any_of(tag_parts.begin(), tag_parts.end(),
                                              [](const std::string& part) { return part.empty(); })) {
        return "the tag '" + spec.tag + "' is not <python>-<abi>-<platform>";
    }
    if (spec.tag.find_first_of("/\\ \t\r\n") != std::string::npos) return "the tag '" + spec.tag + "' is malformed";
    return {};
}

}  // namespace

// Why an archive path is refused, or empty when it is fine. A wheel is extracted by installers on every
// platform, so a path that could land outside the install tree or name an alternate stream is rejected.
std::string archive_path_problem(std::string_view path) {
    if (path.empty()) return "it is empty";
    if (path.front() == '/') return "it is absolute";
    if (path.back() == '/') return "it names a directory (wheels hold no directory entries)";
    std::size_t start = 0;
    while (start <= path.size()) {
        std::size_t end = path.find('/', start);
        if (end == std::string_view::npos) end = path.size();
        const std::string_view component = path.substr(start, end - start);
        if (component.empty()) return "it has an empty component";
        if (component == "." || component == "..") return "it has a '.' or '..' component";
        for (const char c : component) {
            const auto byte = static_cast<unsigned char>(c);
            if (byte < 0x20 || byte == 0x7F) return "it contains a control character";
            if (c == '\\') return "it contains a backslash";
            if (c == ':') return "it contains ':'";
        }
        start = end + 1;
    }
    return {};
}

std::string wheel_filename(const WheelSpec& spec) {
    return wheel_escape(spec.metadata.name) + "-" + spec.metadata.version + "-" + spec.tag + ".whl";
}

std::string dist_info_dirname(const WheelSpec& spec) {
    return wheel_escape(spec.metadata.name) + "-" + spec.metadata.version + ".dist-info";
}

std::string data_dirname(const WheelSpec& spec) {
    return wheel_escape(spec.metadata.name) + "-" + spec.metadata.version + ".data";
}

std::string render_metadata(const CoreMetadata& metadata) {
    std::string out;
    const auto header = [&out](std::string_view name, std::string_view value) {
        out += name;
        out += ": ";
        out += single_line(value);
        out += '\n';
    };
    // Authors and maintainers: a bare name goes to `<Role>`, a person with an email to `<Role>-email` as
    // `Name <email>` (the mapping of pyproject.toml's `authors`/`maintainers`).
    const auto people = [&header](std::string_view role, const std::vector<Person>& persons) {
        std::vector<std::string> names;
        std::vector<std::string> mailboxes;
        for (const Person& person : persons) {
            if (!person.email.empty()) {
                mailboxes.push_back(format_address(person));
            } else if (!single_line(person.name).empty()) {
                names.push_back(single_line(person.name));
            }
        }
        if (!names.empty()) header(role, join(names, ", "));
        if (!mailboxes.empty()) header(std::string(role) + "-email", join(mailboxes, ", "));
    };

    header("Metadata-Version", "2.4");
    header("Name", metadata.name);
    header("Version", metadata.version);
    if (!single_line(metadata.summary).empty()) header("Summary", metadata.summary);
    if (!metadata.keywords.empty()) header("Keywords", join(metadata.keywords, ","));
    people("Author", metadata.authors);
    people("Maintainer", metadata.maintainers);
    if (!metadata.license_expression.empty()) {
        header("License-Expression", metadata.license_expression);
    } else if (!single_line(metadata.license).empty()) {
        header("License", metadata.license);
    }
    for (const std::string& license_file : metadata.license_files) header("License-File", license_file);
    for (const std::string& classifier : metadata.classifiers) header("Classifier", classifier);
    for (const auto& [label, url] : metadata.project_urls) header("Project-URL", label + ", " + url);

    for (const Requirement& requirement : metadata.requires_dist) {
        header("Requires-Dist", format_requirement(requirement));
    }

    // Extras sorted by their normalized name; a group's requirements follow its `Provides-Extra`. Groups that
    // normalize to the same name share one `Provides-Extra`, which must be declared once.
    std::vector<std::pair<std::string, const CoreMetadata::ExtraGroup*>> groups;
    for (const CoreMetadata::ExtraGroup& group : metadata.extras) {
        groups.emplace_back(normalize_extra(group.extra), &group);
    }
    std::stable_sort(groups.begin(), groups.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
    const std::string* declared = nullptr;
    for (const auto& [extra, group] : groups) {
        if (declared == nullptr || *declared != extra) header("Provides-Extra", extra);
        declared = &extra;
        for (const Requirement& requirement : group->requires_dist) {
            header("Requires-Dist", format_requirement(marker_and_extra(requirement, extra)));
        }
    }

    if (!metadata.description_content_type.empty()) {
        header("Description-Content-Type", metadata.description_content_type);
    }
    if (!metadata.description.empty()) {
        out += '\n';
        out += normalize_newlines(metadata.description);
    }
    return out;
}

std::string render_wheel_file(const WheelSpec& spec) {
    std::string out = "Wheel-Version: 1.0\n";
    out += "Generator: " + single_line(spec.generator.empty() ? std::string("natpy") : spec.generator) + "\n";
    out += std::string("Root-Is-Purelib: ") + (spec.root_is_purelib ? "true" : "false") + "\n";
    for (const std::string& tag : expand_tag(spec.tag)) out += "Tag: " + single_line(tag) + "\n";
    return out;
}

std::string render_record(const std::vector<RecordEntry>& entries, const std::string& record_path) {
    std::string out;
    for (const RecordEntry& entry : entries) {
        out += csv_field(entry.path);
        out += ",sha256=";
        out += entry.sha256_b64;
        out += ',';
        out += std::to_string(entry.size);
        out += '\n';
    }
    out += csv_field(record_path);
    out += ",,\n";
    return out;
}

WheelResult write_wheel(const std::filesystem::path& out_dir, const WheelSpec& spec) {
    namespace fs = std::filesystem;

    WheelResult result;
    const auto failed = [&result](const std::string& why) {
        result.ok = false;
        result.error = why;
        return result;
    };

    if (const std::string problem = spec_problem(spec); !problem.empty()) {
        return failed("invalid wheel metadata: " + problem);
    }

    const std::string filename = wheel_filename(spec);
    const std::string dist_info = dist_info_dirname(spec);
    const std::string dist_info_prefix = dist_info + "/";
    const std::string wheel_label = "wheel '" + filename + "'";

    // ---- the order: the payload by path, METADATA, WHEEL, the other .dist-info files by path, RECORD ---------
    WheelFile metadata{dist_info_prefix + "METADATA", {}, render_metadata(spec.metadata)};
    WheelFile wheel_file{dist_info_prefix + "WHEEL", {}, render_wheel_file(spec)};
    const std::string record_path = dist_info_prefix + "RECORD";
    std::vector<const WheelFile*> payload;
    std::vector<const WheelFile*> dist_info_files;
    std::set<std::string> seen;
    std::uint64_t total_bytes = 0;
    for (const WheelFile& file : spec.files) {
        const std::string& path = file.archive_path;
        if (const std::string problem = archive_path_problem(path); !problem.empty()) {
            return failed(wheel_label + ": the entry path '" + path + "' is invalid: " + problem);
        }
        if (!seen.insert(path).second) return failed(wheel_label + ": the entry '" + path + "' appears twice");
        if (path == metadata.archive_path || path == wheel_file.archive_path || path == record_path) {
            return failed(wheel_label + ": '" + path + "' is generated and must not be supplied");
        }
        const bool in_dist_info = path.starts_with(dist_info_prefix);
        if (!in_dist_info && path.substr(0, path.find('/')).ends_with(".dist-info")) {
            return failed(wheel_label + ": the entry '" + path + "' is in a second .dist-info directory");
        }
        (in_dist_info ? dist_info_files : payload).push_back(&file);
        std::error_code ec;   // a source that is missing is reported when it is added
        total_bytes += file.contents.has_value() ? file.contents->size()
                                                 : fs::file_size(driver::extended_path(file.source), ec);
    }
    const auto by_path = [](const WheelFile* a, const WheelFile* b) { return a->archive_path < b->archive_path; };
    std::sort(payload.begin(), payload.end(), by_path);
    std::sort(dist_info_files.begin(), dist_info_files.end(), by_path);
    std::vector<const WheelFile*> members = std::move(payload);
    members.insert(members.end(), {&metadata, &wheel_file});
    members.insert(members.end(), dist_info_files.begin(), dist_info_files.end());

    // ---- each entry is digested as it is stored, so RECORD describes exactly what the wheel holds ------------
    ZipWriter zip;
    ZipOptions options;
    options.force_zip64 = zip64_required(total_bytes, members.size() + 1);
    const auto fill = [&](const fs::path& temporary) {
        std::vector<RecordEntry> records;
        zip.open(temporary, options);
        for (const WheelFile* member : members) {
            EntryDigest digest;
            if (member->contents.has_value()) {
                zip.add_bytes(member->archive_path, *member->contents, &digest);
            } else {
                zip.add_file(member->archive_path, member->source, &digest);
            }
            records.push_back({member->archive_path, base64url_nopad(digest.sha256), digest.size});
        }
        return zip.add_bytes(record_path, render_record(records, record_path)) && zip.finish();   // the first error sticks
    };
    const fs::path final_path = out_dir / filename;
    if (!driver::place_atomically(final_path, fill)) {
        return failed(wheel_label + ": " + (zip.error().empty() ? "cannot write '" + display_path(final_path) + "'" : zip.error()));
    }
    result.ok = true;
    result.path = final_path;
    return result;
}

}  // namespace natpy::package
