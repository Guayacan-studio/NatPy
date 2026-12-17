// wheel.cpp -- see wheel.h.

#include "wheel.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <set>
#include <system_error>
#include <thread>

#include "../driver/long_path.h"
#include "sha256.h"
#include "zip_writer.h"

namespace natpy::package {

namespace {

// A path as UTF-8 for messages; never throws, unlike path::string() on Windows.
std::string display_path(const std::filesystem::path& path) {
    const std::u8string text = path.generic_u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

bool starts_with(std::string_view text, std::string_view prefix) {
    return text.size() >= prefix.size() && text.compare(0, prefix.size(), prefix) == 0;
}

bool ends_with(std::string_view text, std::string_view suffix) {
    return text.size() >= suffix.size() && text.compare(text.size() - suffix.size(), suffix.size(), suffix) == 0;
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
    while (true) {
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
            if (i + 1 < text.size() && text[i + 1] == '\n') ++i;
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
    const std::vector<std::string> parts = split(tag, '-');
    if (parts.size() != 3) return {tag};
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

// One archive entry in its final position. The bytes come from `borrowed` (the caller's WheelFile::contents),
// `owned` (generated text) or, when neither is set, the file at `source`.
struct Member {
    std::string path;
    std::filesystem::path source;
    const std::string* borrowed = nullptr;
    std::optional<std::string> owned;
    RecordEntry record;

    const std::string* bytes() const { return owned.has_value() ? &*owned : borrowed; }
};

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

// A name unique enough that two writers of the same wheel never share a partial file.
std::string partial_suffix() {
    static std::atomic<std::uint64_t> counter{0};
    const auto ticks = static_cast<std::uint64_t>(std::chrono::steady_clock::now().time_since_epoch().count());
    static const char hex_digits[] = "0123456789abcdef";
    std::uint64_t value = ticks * 0x9E3779B97F4A7C15ull + counter.fetch_add(1);
    std::string out;
    for (int i = 0; i < 16; ++i) {
        out += hex_digits[value & 0xF];
        value >>= 4;
    }
    return out + ".partial";
}

// Moves `from` over `to`, replacing a wheel that is already there. Not every platform's rename replaces an existing
// file, and on Windows a virus scanner or indexer can hold a freshly written file open for a moment, so a failed
// move is retried a few times with a growing pause.
std::error_code replace_file(const std::filesystem::path& from, const std::filesystem::path& to) {
    namespace fs = std::filesystem;
    std::error_code ec;
    for (int attempt = 0; attempt < 6; ++attempt) {
        if (attempt > 0) std::this_thread::sleep_for(std::chrono::milliseconds(50 * attempt));
        fs::rename(from, to, ec);
        if (!ec) return ec;
        std::error_code probe;
        if (fs::exists(to, probe)) {
            fs::remove(to, probe);
            ec.clear();
            fs::rename(from, to, ec);
            if (!ec) return ec;
        }
    }
    return ec;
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

    // ---- classify the caller's entries ---------------------------------------------------------------------
    std::vector<Member> payload;
    std::vector<Member> dist_info_extras;
    std::set<std::string> seen;
    for (const WheelFile& file : spec.files) {
        if (const std::string problem = archive_path_problem(file.archive_path); !problem.empty()) {
            return failed(wheel_label + ": the entry path '" + file.archive_path + "' is invalid: " + problem);
        }
        if (!seen.insert(file.archive_path).second) {
            return failed(wheel_label + ": the entry '" + file.archive_path + "' appears twice");
        }
        if (!file.contents.has_value() && file.source.empty()) {
            return failed(wheel_label + ": the entry '" + file.archive_path +
                          "' has neither contents nor a source file");
        }
        Member member;
        member.path = file.archive_path;
        member.source = file.source;
        if (file.contents.has_value()) member.borrowed = &*file.contents;

        if (starts_with(file.archive_path, dist_info_prefix)) {
            const std::string_view rest = std::string_view(file.archive_path).substr(dist_info_prefix.size());
            if (rest == "METADATA" || rest == "WHEEL" || rest == "RECORD") {
                return failed(wheel_label + ": '" + file.archive_path + "' is generated and must not be supplied");
            }
            dist_info_extras.push_back(std::move(member));
        } else {
            const std::string first_component = file.archive_path.substr(0, file.archive_path.find('/'));
            if (ends_with(first_component, ".dist-info")) {
                return failed(wheel_label + ": the entry '" + file.archive_path +
                              "' is in a second .dist-info directory");
            }
            payload.push_back(std::move(member));
        }
    }
    const auto by_path = [](const Member& a, const Member& b) { return a.path < b.path; };
    std::sort(payload.begin(), payload.end(), by_path);
    std::sort(dist_info_extras.begin(), dist_info_extras.end(), by_path);

    // ---- the final order: payload, METADATA, WHEEL, the other .dist-info files, RECORD ----------------------
    std::vector<Member> members = std::move(payload);
    {
        Member metadata;
        metadata.path = dist_info_prefix + "METADATA";
        metadata.owned = render_metadata(spec.metadata);
        members.push_back(std::move(metadata));
        Member wheel_file;
        wheel_file.path = dist_info_prefix + "WHEEL";
        wheel_file.owned = render_wheel_file(spec);
        members.push_back(std::move(wheel_file));
        for (Member& extra : dist_info_extras) members.push_back(std::move(extra));
    }

    // ---- digests, in their own streaming pass --------------------------------------------------------------
    std::uint64_t total_bytes = 0;
    std::vector<RecordEntry> record_entries;
    record_entries.reserve(members.size());
    for (Member& member : members) {
        Sha256Digest digest{};
        std::uint64_t size = 0;
        if (const std::string* bytes = member.bytes()) {
            digest = sha256(*bytes);
            size = bytes->size();
        } else {
            std::string error;
            const std::optional<FileDigest> file_digest = sha256_file(member.source, &error);
            if (!file_digest.has_value()) return failed(wheel_label + ": " + error);
            digest = file_digest->sha256;
            size = file_digest->size;
        }
        member.record.path = member.path;
        member.record.sha256_b64 = base64url_nopad(digest);
        member.record.size = size;
        record_entries.push_back(member.record);
        total_bytes += size;
    }
    const std::string record_path = dist_info_prefix + "RECORD";
    const std::string record_text = render_record(record_entries, record_path);
    total_bytes += record_text.size();

    // ---- write to a partial file, then move it into place ---------------------------------------------------
    std::error_code ec;
    fs::create_directories(driver::extended_path(out_dir.empty() ? fs::path(".") : out_dir), ec);
    if (ec) return failed(wheel_label + ": cannot create '" + display_path(out_dir) + "': " + ec.message());

    const fs::path final_path = out_dir / filename;
    const fs::path partial_path = out_dir / (filename + "." + partial_suffix());

    ZipOptions options;
    options.force_zip64 = zip64_required(total_bytes, members.size() + 1);
    ZipWriter zip;
    if (!zip.open(partial_path, options)) return failed(wheel_label + ": " + zip.error());
    for (const Member& member : members) {
        bool added = false;
        if (const std::string* bytes = member.bytes()) {
            added = zip.add_bytes(member.path, *bytes);
        } else {
            // The digest and the size in RECORD describe the file as it was hashed; a file that changed since then
            // would make the wheel disagree with its own RECORD.
            std::error_code size_ec;
            const std::uintmax_t size_now = fs::file_size(driver::extended_path(member.source), size_ec);
            if (size_ec || size_now != member.record.size) {
                return failed(wheel_label + ": '" + display_path(member.source) +
                              "' changed while the wheel was being written");
            }
            added = zip.add_file(member.path, member.source);
        }
        if (!added) return failed(wheel_label + ": " + zip.error());
    }
    if (!zip.add_bytes(record_path, record_text)) return failed(wheel_label + ": " + zip.error());
    if (!zip.finish()) return failed(wheel_label + ": " + zip.error());

    const fs::path real_partial = driver::extended_path(partial_path);
    const fs::path real_final = driver::extended_path(final_path);
    ec = replace_file(real_partial, real_final);
    if (ec) {
        const std::string why = ec.message();
        std::error_code ignored;
        fs::remove(real_partial, ignored);
        return failed(wheel_label + ": cannot move the finished wheel to '" + display_path(final_path) + "': " + why);
    }

    result.ok = true;
    result.path = final_path;
    result.error.clear();
    return result;
}

}  // namespace natpy::package
