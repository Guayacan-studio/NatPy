#!/usr/bin/env python3
"""The compiler wheel and the release checks of NatPy's packaging, in standard-library Python only.

`scons package wheel=1` (builder/packaging_support.py) calls `build_compiler_wheel` on the tree that
`stage_package_contents` stages for the zip and the dmg, and the release pipeline (the root Jenkinsfile) runs
`check-release` before it publishes. Layouts, names and versions are specified in
docs/04-compiler-internals/wheel-distribution.md (sections 3, 4.3 and 9) and docs/04-compiler-internals/packaging.md
(section 5). `version_from_git_describe` implements the same mapping as `src/package/pep.cpp`; both are tested against
tests/unit/data/pep440_git_describe_vectors.txt.

This module imports nothing from SCons or from the rest of `builder/`, so it also runs as a plain script:

    python builder/wheel_support.py                          the self-test; exits 1 on a failure (`scons test_cpp`)
    python builder/wheel_support.py version <describe>       the PEP 440 version of a `git describe` string
    python builder/wheel_support.py check-release <tag> ...  the release gate of the root Jenkinsfile
    python builder/wheel_support.py stdlib-plan [--natpy X]  the stdlib project's variants, read from its pyproject.toml
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import csv
import glob
import hashlib
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import tomllib
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VECTORS_PATH = REPO_ROOT / "tests" / "unit" / "data" / "pep440_git_describe_vectors.txt"
STDLIB_PROJECT_DIR = REPO_ROOT / "runtime" / "python" / "natpy_stdlib"

# `natpy` on PyPI is another project; the program, the import package and `lib/natpy/` keep the short name.
COMPILER_DIST = "natpy-compiler"
STDLIB_DIST = "natpy-stdlib"
COMPILER_SUMMARY = "Ahead-of-time compiler that transpiles statically-typed Python modules into native C++"
COMPILER_LICENSE = "MIT"
COMPILER_URLS = (("Repository", "https://github.com/guayacan-studio/natpy"),)

# ---------------------------------------------------------------------------------------------------------------
# Names (PEP 503 / PEP 685) and versions (PEP 440)
# ---------------------------------------------------------------------------------------------------------------

_SPACE = " \t\n\r\f\v"
_ASCII_LOWER = {code: code + 32 for code in range(ord("A"), ord("Z") + 1)}


def _lower_ascii(text: str) -> str:
    return text.translate(_ASCII_LOWER)


def normalize_name(name: str) -> str:
    """PEP 503 / PEP 685: lowercase, every run of `-`, `_` and `.` replaced by one `-`."""
    return re.sub(r"[-_.]+", "-", _lower_ascii(name))


def wheel_escape(name: str) -> str:
    """The spelling of a distribution name in wheel file names, `.dist-info` and `.data` directories."""
    return normalize_name(name).replace("-", "_")


@dataclass
class Version:
    """A parsed PEP 440 version `[N!]N(.N)*[{a|b|rc}N][.postN][.devN][+local]`."""

    epoch: int = 0
    release: list[int] = field(default_factory=lambda: [0])
    pre: tuple[str, int] | None = None  # ("a" | "b" | "rc", number)
    post: int | None = None
    dev: int | None = None
    local: list[str] = field(default_factory=list)


def _is_digit(char: str) -> bool:
    return "0" <= char <= "9"


def _is_lower_alpha(char: str) -> bool:
    return "a" <= char <= "z"


def _is_lower_hex(char: str) -> bool:
    return _is_digit(char) or "a" <= char <= "f"


def _is_separator(char: str) -> bool:
    return char in ("-", "_", ".")


class _Cursor:
    """A position in the text being scanned; `copy()` makes the lookahead of the parser."""

    __slots__ = ("text", "pos")

    def __init__(self, text: str, pos: int = 0) -> None:
        self.text = text
        self.pos = pos

    def copy(self) -> "_Cursor":
        return _Cursor(self.text, self.pos)

    def at_end(self) -> bool:
        return self.pos >= len(self.text)

    def peek(self, ahead: int = 0) -> str:
        index = self.pos + ahead
        return self.text[index] if index < len(self.text) else "\0"

    def consume(self, char: str) -> bool:
        if not self.at_end() and self.text[self.pos] == char:
            self.pos += 1
            return True
        return False

    def consume_word(self, word: str) -> bool:
        if self.text.startswith(word, self.pos):
            self.pos += len(word)
            return True
        return False

    def skip_separator(self) -> None:
        if not self.at_end() and _is_separator(self.text[self.pos]):
            self.pos += 1

    def number(self) -> int | None:
        """One or more digits as a number; None (and nothing consumed) when no digit is next."""
        if not _is_digit(self.peek()):
            return None
        start = self.pos
        while _is_digit(self.peek()):
            self.pos += 1
        value = int(self.text[start : self.pos])
        if value >= 1 << 64:
            raise ValueError("a number does not fit in 64 bits")
        return value

    def optional_number(self) -> int:
        """An optional separator followed by a number; the separator is only consumed together with the number."""
        ahead = self.copy()
        ahead.skip_separator()
        value = ahead.number()
        if value is None:
            return 0
        self.pos = ahead.pos
        return value


# The spellings of the pre-release markers, longest first where one is a prefix of another.
_PRE_RELEASE_SPELLINGS = (
    ("alpha", "a"),
    ("a", "a"),
    ("beta", "b"),
    ("b", "b"),
    ("preview", "rc"),
    ("pre", "rc"),
    ("c", "rc"),
    ("rc", "rc"),
)


def _local_segment(segment: str) -> str:
    return str(int(segment)) if segment.isascii() and segment.isdigit() else segment


def _parse_version(text: str) -> Version:
    cursor = _Cursor(_lower_ascii(text.strip(_SPACE)))
    cursor.consume("v")
    version = Version(release=[])

    # [N!]
    ahead = cursor.copy()
    epoch = ahead.number()
    if epoch is not None and ahead.consume("!"):
        version.epoch = epoch
        cursor = ahead

    # N(.N)*
    part = cursor.number()
    if part is None:
        raise ValueError("a version starts with a number")
    version.release.append(part)
    while cursor.peek() == "." and _is_digit(cursor.peek(1)):
        cursor.consume(".")
        version.release.append(cursor.number() or 0)

    # {a|b|rc}N, with the spellings alpha, beta, c, pre and preview
    ahead = cursor.copy()
    ahead.skip_separator()
    for word, kind in _PRE_RELEASE_SPELLINGS:
        if ahead.consume_word(word):
            version.pre = (kind, ahead.optional_number())
            cursor = ahead
            break

    # .postN, with the spellings -N, rev and r
    ahead = cursor.copy()
    post: int | None = None
    if ahead.peek() == "-" and _is_digit(ahead.peek(1)):
        ahead.consume("-")
        post = ahead.number()
    else:
        ahead.skip_separator()
        if ahead.consume_word("post") or ahead.consume_word("rev") or ahead.consume_word("r"):
            post = ahead.optional_number()
    if post is not None:
        version.post = post
        cursor = ahead

    # .devN
    ahead = cursor.copy()
    ahead.skip_separator()
    if ahead.consume_word("dev"):
        version.dev = ahead.optional_number()
        cursor = ahead

    # +local
    if cursor.consume("+"):
        segment_open = True  # a segment must follow the '+' and every separator
        segment = ""
        while not cursor.at_end():
            char = cursor.peek()
            if _is_lower_alpha(char) or _is_digit(char):
                segment += char
                segment_open = False
                cursor.consume(char)
            elif _is_separator(char) and segment:
                version.local.append(_local_segment(segment))
                segment = ""
                segment_open = True
                cursor.consume(char)
            else:
                break
        if segment:
            version.local.append(_local_segment(segment))
        if segment_open:
            raise ValueError("the local version after '+' is empty or ends with a separator")

    if not cursor.at_end():
        raise ValueError(f"unexpected '{cursor.peek()}'")
    return version


def parse_version(text: str) -> Version:
    """Parses `text` as a PEP 440 version, accepting every spelling PEP 440 normalizes (`V1.0RC1`, `1.0-alpha.2`,
    `1.0.post`, `1.0-1`, ...). Raises ValueError for anything else."""
    try:
        return _parse_version(text)
    except ValueError as error:
        raise ValueError(f"invalid PEP 440 version '{text}': {error}") from None


def format_version(version: Version) -> str:
    """The canonical spelling: `format_version(parse_version("V1.0.0-RC1")) == "1.0.0rc1"`."""
    out = f"{version.epoch}!" if version.epoch else ""
    out += ".".join(str(number) for number in version.release)
    if version.pre is not None:
        out += f"{version.pre[0]}{version.pre[1]}"
    if version.post is not None:
        out += f".post{version.post}"
    if version.dev is not None:
        out += f".dev{version.dev}"
    if version.local:
        out += "+" + ".".join(version.local)
    return out


# git abbreviates an object name to at least 4 hexadecimal digits and, by default, to 7 or more.
_MINIMUM_HASH_LENGTH = 4
_DEFAULT_HASH_LENGTH = 7
_FULL_HASH_LENGTH = 40


def _is_abbreviated_hash(text: str, minimum_length: int) -> bool:
    """`git describe --always` prints just the abbreviated commit hash when no tag is reachable."""
    return minimum_length <= len(text) <= _FULL_HASH_LENGTH and all(_is_lower_hex(char) for char in text)


def version_from_git_describe(describe: str) -> str:
    """Maps the output of `git describe --tags [--dirty]` (or the `NATPY_VERSION` natpy is stamped with) to a PEP 440
    version string, exactly as `version_from_git_describe` of src/package/pep.cpp does. Rules, in order:

    - a trailing `-dirty` is stripped and adds the local segment `dirty`;
    - `unknown` (no git metadata at build time) gives `0+unknown`; a bare abbreviated hash (7 to 40 lowercase
      hexadecimal digits, tested before the tag rules so an all-digit hash is never read as a version number) gives
      `0+g<hash>`;
    - `<tag>-<N>-g<hash>` splits into tag, commit count N and hash; the tag loses a leading `v`/`V` and must be a
      PEP 440 version, which is canonicalized;
    - N == 0 (or no count) leaves the tag; N > 0 on a tag without a post/dev segment gives `<tag>.post<N>+g<hash>`,
      and on a tag that has one gives `<tag>+d<N>.g<hash>`.

    Raises ValueError when the tag is not a PEP 440 version.
    """
    text = describe.strip(_SPACE)
    dirty = text.endswith("-dirty")
    if dirty:
        text = text[: -len("-dirty")]

    version = Version()
    if text == "unknown":
        version.release = [0]
        version.local = ["unknown"]
    elif _is_abbreviated_hash(text, _DEFAULT_HASH_LENGTH):
        version.release = [0]
        version.local = ["g" + text]
    else:
        # `<tag>-<N>-g<hash>`: the tag may itself contain '-', so the suffix is taken from the right.
        tag = text
        commits = 0
        commit_hash = ""
        g = text.rfind("-g")
        if g > 0 and g + 2 < len(text) and all(_is_lower_hex(char) for char in text[g + 2 :]):
            dash = text.rfind("-", 0, g)
            if dash != -1 and g - dash > 1 and all(_is_digit(char) for char in text[dash + 1 : g]):
                commits = int(text[dash + 1 : g])
                if commits >= 1 << 64:
                    raise ValueError(f"the commit count in '{text}' is too large")
                commit_hash = text[g + 2 :]
                tag = text[:dash]

        tag_text = tag[1:] if tag[:1] in ("v", "V") else tag
        try:
            version = parse_version(tag_text)
        except ValueError as error:
            # A shorter abbreviation (`--abbrev=4`) that is not a version either.
            if commit_hash or not _is_abbreviated_hash(text, _MINIMUM_HASH_LENGTH):
                raise ValueError(f"the tag '{tag}' of '{describe}' is not a PEP 440 version ({error})") from None
            version = Version(release=[0], local=["g" + text])
        else:
            if commits > 0:
                if version.post is not None or version.dev is not None:
                    version.local.append(f"d{commits}")
                else:
                    version.post = commits
                version.local.append("g" + commit_hash)
    if dirty:
        version.local.append("dirty")
    return format_version(version)


# ---------------------------------------------------------------------------------------------------------------
# Wheel files: METADATA, WHEEL, RECORD and the deterministic zip
# ---------------------------------------------------------------------------------------------------------------

_EARLIEST_ZIP_SECOND = 315532800  # 1980-01-01T00:00:00Z, the earliest time a ZIP can store
_LATEST_ZIP_SECOND = 4354819198  # 2107-12-31T23:59:58Z, the latest


def _zip_date_time(timestamp: int | None) -> tuple[int, int, int, int, int, int]:
    """The modification time stamped on every entry: `timestamp`, else `SOURCE_DATE_EPOCH` when it holds a plain
    non-negative integer, else 1980-01-01 00:00:00, clamped to what a ZIP stores (two-second units, UTC wall clock, so
    the bytes do not depend on the time zone of the build)."""
    if timestamp is None:
        value = os.environ.get("SOURCE_DATE_EPOCH", "").strip(" \t\r\n")
        timestamp = int(value) if value.isascii() and value.isdigit() and len(value) <= 18 else _EARLIEST_ZIP_SECOND
    stamp = time.gmtime(max(_EARLIEST_ZIP_SECOND, min(timestamp, _LATEST_ZIP_SECOND)))
    return (stamp.tm_year, stamp.tm_mon, stamp.tm_mday, stamp.tm_hour, stamp.tm_min, stamp.tm_sec & ~1)


@dataclass
class _Member:
    """One zip entry: its bytes come from `data` or, when that is None, from the file `source`."""

    arcname: str
    mode: int
    source: Path | None = None
    data: bytes | None = None
    sha256_b64: str = ""
    size: int = 0


def _digest_member(member: _Member) -> None:
    """Fills `sha256_b64` (URL-safe base64, no padding) and `size` in a pass of its own, streaming files."""
    digest = hashlib.sha256()
    size = 0
    if member.data is not None:
        digest.update(member.data)
        size = len(member.data)
    else:
        assert member.source is not None
        with open(member.source, "rb") as stream:
            while chunk := stream.read(1 << 20):
                digest.update(chunk)
                size += len(chunk)
    member.sha256_b64 = base64.urlsafe_b64encode(digest.digest()).rstrip(b"=").decode("ascii")
    member.size = size


def _csv_field(text: str) -> str:
    if not any(char in text for char in ',"\r\n'):
        return text
    return '"' + text.replace('"', '""') + '"'


def _render_record(members: Sequence[_Member], record_path: str) -> str:
    lines = [f"{_csv_field(m.arcname)},sha256={m.sha256_b64},{m.size}\n" for m in members]
    lines.append(f"{_csv_field(record_path)},,\n")
    return "".join(lines)


def _render_metadata(
    *,
    name: str,
    version: str,
    summary: str,
    license_expression: str,
    project_urls: Sequence[tuple[str, str]],
    requires_dist: Sequence[str],
    extras: Mapping[str, Sequence[str]],
) -> str:
    """Core Metadata 2.4 in the order of docs/04-compiler-internals/wheel-distribution.md section 5 (UTF-8, LF, one
    line per header); `extras` maps a normalized extra to its requirements, written without the extra marker."""
    lines = ["Metadata-Version: 2.4", f"Name: {name}", f"Version: {version}"]
    if summary:
        lines.append(f"Summary: {summary}")
    if license_expression:
        lines.append(f"License-Expression: {license_expression}")
    lines += [f"Project-URL: {label}, {url}" for label, url in project_urls]
    lines += [f"Requires-Dist: {requirement}" for requirement in requires_dist]
    for extra in sorted(extras):
        lines.append(f"Provides-Extra: {extra}")
        lines += [f'Requires-Dist: {requirement}; extra == "{extra}"' for requirement in extras[extra]]
    return "\n".join(lines) + "\n"


def _render_wheel_file(generator: str, root_is_purelib: bool, tag: str) -> str:
    return (
        "Wheel-Version: 1.0\n"
        f"Generator: {generator}\n"
        f"Root-Is-Purelib: {'true' if root_is_purelib else 'false'}\n"
        f"Tag: {tag}\n"
    )


def _write_wheel_zip(
    out_dir: Path,
    filename: str,
    dist_info: str,
    payload: Sequence[_Member],
    metadata: str,
    wheel_file: str,
    timestamp: int | None,
) -> Path:
    """Writes the wheel: the payload sorted by path, then METADATA, WHEEL and RECORD (the `.dist-info` directory is
    always last, RECORD its last entry), no directory entries, deflate level 6 and one timestamp, so identical inputs
    give identical bytes. A failed write leaves no partial file."""
    members = sorted(payload, key=lambda m: m.arcname.encode("utf-8"))
    for member in members:
        if member.arcname.startswith("/") or "\\" in member.arcname or ".." in member.arcname.split("/"):
            raise ValueError(f"invalid wheel entry path '{member.arcname}'")
    members.append(_Member(f"{dist_info}/METADATA", 0o644, data=metadata.encode("utf-8")))
    members.append(_Member(f"{dist_info}/WHEEL", 0o644, data=wheel_file.encode("utf-8")))
    for member in members:
        _digest_member(member)
    record_path = f"{dist_info}/RECORD"
    members.append(_Member(record_path, 0o644, data=_render_record(members, record_path).encode("utf-8")))

    date_time = _zip_date_time(timestamp)
    out_dir.mkdir(parents=True, exist_ok=True)
    final_path = out_dir / filename
    partial_path = out_dir / f"{filename}.{os.getpid()}.partial"
    try:
        with zipfile.ZipFile(partial_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            for member in members:
                info = zipfile.ZipInfo(member.arcname, date_time)
                info.compress_type = zipfile.ZIP_DEFLATED  # level: zlib's default, 6
                info.create_system = 3  # Unix, so the permission bits below mean the same on every build host
                info.external_attr = (stat.S_IFREG | member.mode) << 16
                if member.data is not None:
                    archive.writestr(info, member.data)
                else:
                    assert member.source is not None
                    info.file_size = member.size  # lets zipfile decide on ZIP64 before it streams
                    with open(member.source, "rb") as source, archive.open(info, "w") as target:
                        shutil.copyfileobj(source, target, 1 << 20)
        os.replace(partial_path, final_path)
    finally:
        partial_path.unlink(missing_ok=True)
    return final_path


# ---------------------------------------------------------------------------------------------------------------
# The compiler wheel
# ---------------------------------------------------------------------------------------------------------------


def parse_imported_dll_names(objdump_output: str) -> list[str]:
    """The `DLL Name:` lines of `llvm-objdump -p` / `objdump -p` output: the imports of a PE file. The `DLL name:`
    line of an export table (the DLL's own name) is not an import and is not matched."""
    return re.findall(r"^\s*DLL Name:\s*(\S+)", objdump_output, re.MULTILINE)


def imported_dll_names(binary: Path, objdump: str) -> list[str]:
    """The DLLs a PE file imports, from `<objdump> -p`."""
    result = subprocess.run([objdump, "-p", str(binary)], capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise RuntimeError(f"{objdump} -p {binary} failed (exit {result.returncode}): {result.stderr.strip()}")
    return parse_imported_dll_names(result.stdout)


def select_runtime_dlls(
    executable: Path, candidates: Sequence[Path], imports_of: Callable[[Path], Iterable[str]]
) -> list[Path]:
    """The candidates `executable` really needs: those it imports and, recursively, those the selected ones import.
    Names compare case-insensitively, as Windows resolves them."""
    by_name = {candidate.name.lower(): candidate for candidate in candidates}
    selected: dict[str, Path] = {}
    pending = [executable]
    while pending:
        for name in imports_of(pending.pop()):
            key = name.lower()
            if key in by_name and key not in selected:
                selected[key] = by_name[key]
                pending.append(by_name[key])
    return [selected[key] for key in sorted(selected)]


_MACHO_FAT_MAGICS = {0xCAFEBABE: False, 0xCAFEBABF: True}  # big-endian magic -> 64-bit fat_arch records
_MACHO_THIN_MAGICS = {0xFEEDFACF: True, 0xFEEDFACE: False}  # little-endian magic -> 64-bit header
_MACHO_CPU_ARCHITECTURES = {0x01000007: "x86_64", 0x0100000C: "arm64"}
_LC_VERSION_MIN_MACOSX = 0x24
_LC_BUILD_VERSION = 0x32
_PLATFORM_MACOS = 1


def _macho_slice_min_os(data: bytes, offset: int) -> tuple[str, tuple[int, int] | None]:
    """The architecture and the minimum macOS version (major, minor) one thin Mach-O slice declares."""
    (magic,) = struct.unpack_from("<I", data, offset)
    if magic not in _MACHO_THIN_MAGICS:
        raise ValueError(f"not a little-endian Mach-O slice (magic {magic:#x})")
    header_size = 32 if _MACHO_THIN_MAGICS[magic] else 28
    cpu_type, _cpu_subtype, _file_type, command_count, _commands_size = struct.unpack_from("<iIIII", data, offset + 4)
    architecture = _MACHO_CPU_ARCHITECTURES.get(cpu_type & 0xFFFFFFFF)
    if architecture is None:
        raise ValueError(f"unsupported Mach-O CPU type {cpu_type & 0xFFFFFFFF:#x}")
    minimum: tuple[int, int] | None = None
    cursor = offset + header_size
    for _ in range(command_count):
        command, size = struct.unpack_from("<II", data, cursor)
        encoded: int | None = None
        if command == _LC_BUILD_VERSION:
            platform, minos = struct.unpack_from("<II", data, cursor + 8)
            encoded = minos if platform == _PLATFORM_MACOS else None
        elif command == _LC_VERSION_MIN_MACOSX:
            (encoded,) = struct.unpack_from("<I", data, cursor + 8)
        if encoded is not None:
            minimum = (encoded >> 16, (encoded >> 8) & 0xFF)
        cursor += size
    return architecture, minimum


def macho_min_os(binary: Path) -> dict[str, tuple[int, int] | None]:
    """Architecture -> minimum macOS version of a Mach-O executable, thin or fat. It reads the `LC_BUILD_VERSION` /
    `LC_VERSION_MIN_MACOSX` load commands that `otool -l` and `vtool -show-build` print, so no Xcode tool is needed."""
    try:
        with open(binary, "rb") as stream:
            head = stream.read(4096)
            (fat_magic,) = struct.unpack_from(">I", head, 0)
            if fat_magic in _MACHO_FAT_MAGICS:
                record = ">iiQQII" if _MACHO_FAT_MAGICS[fat_magic] else ">iiIII"
                (count,) = struct.unpack_from(">I", head, 4)
                if count == 0 or count > 8:
                    raise ValueError(f"{binary} is not a Mach-O universal binary")
                record_size = struct.calcsize(record)
                offsets = [struct.unpack_from(record, head, 8 + i * record_size)[2] for i in range(count)]
            else:
                offsets = [0]
            slices: dict[str, tuple[int, int] | None] = {}
            for slice_offset in offsets:
                stream.seek(slice_offset)
                thin = stream.read(32)
                (magic,) = struct.unpack_from("<I", thin, 0)
                if magic not in _MACHO_THIN_MAGICS:
                    raise ValueError(f"{binary} is not a Mach-O executable")
                (commands_size,) = struct.unpack_from("<I", thin, 20)
                stream.seek(slice_offset)
                architecture, minimum = _macho_slice_min_os(stream.read(32 + commands_size), 0)
                slices[architecture] = minimum
            return slices
    except struct.error as error:
        raise ValueError(f"{binary} is not a Mach-O executable ({error})") from None


def macos_platform_tag(binary: Path) -> str:
    """The wheel platform tag of a macOS executable: `macosx_<major>_0_universal2` for a fat x86_64 + arm64 binary,
    `macosx_<major>_0_arm64` / `_x86_64` for a thin one (`macosx_10_<minor>_...` below macOS 11). The version is the
    highest minimum OS among the slices, read from the binary, so the tag never promises a macOS the binary does not
    run on."""
    slices = macho_min_os(Path(binary))
    if set(slices) == {"x86_64", "arm64"}:
        architecture = "universal2"
    elif len(slices) == 1:
        architecture = next(iter(slices))
    else:
        raise ValueError(f"{binary}: unsupported architecture set {sorted(slices)}")
    versions = [version for version in slices.values() if version is not None]
    if len(versions) != len(slices):
        raise ValueError(f"{binary}: a slice declares no minimum macOS version (no LC_BUILD_VERSION)")
    major, minor = max(versions)
    return f"macosx_{major}_0_{architecture}" if major >= 11 else f"macosx_{major}_{minor}_{architecture}"


def linux_platform_tag(binary: Path, objdump: str) -> str:
    """The wheel platform tag of a Linux x86_64 executable, `manylinux_<major>_<minor>_x86_64`: the newest glibc one of its
    symbols needs. Raises ValueError when it loads a library other than glibc's own, which no such tag promises."""
    listing = subprocess.run([objdump, "-p", str(binary)], capture_output=True, encoding="utf-8", check=True).stdout
    return manylinux_tag_of_listing(listing, str(binary))


def manylinux_tag_of_listing(listing: str, name: str) -> str:
    """`linux_platform_tag` over the output of `objdump -p`."""
    needed = re.findall(r"^\s*NEEDED\s+(\S+)", listing, re.MULTILINE)
    glibc = re.compile(r"(?:libc|libm|libdl|libpthread|librt|ld-linux-x86-64)\.so\.\d+")
    if foreign := [library for library in needed if not glibc.fullmatch(library)]:
        raise ValueError(f"{name}: it loads {', '.join(foreign)}, which a manylinux wheel cannot rely on")
    versions = [(int(major), int(minor)) for major, minor in re.findall(r"\bGLIBC_(\d+)\.(\d+)", listing)]
    if not versions:
        raise ValueError(f"{name}: it names no glibc version")
    return "manylinux_{}_{}_x86_64".format(*max(versions))


def _tree_members(root: Path, arc_prefix: str, mode: int) -> list[_Member]:
    members = []
    for directory, directory_names, file_names in os.walk(root):
        directory_names.sort()
        for file_name in sorted(file_names):
            path = Path(directory) / file_name
            relative = path.relative_to(root).as_posix()
            members.append(_Member(f"{arc_prefix}/{relative}", mode, source=path))
    return members


def build_compiler_wheel(
    stage_dir: Path,
    out_dir: Path,
    natpy_version_raw: str,
    platform_tag: str,
    stdlib_extras: Sequence[str],
    *,
    runtime_dll_candidates: Sequence[Path] = (),
    objdump: str | None = None,
    imports_of: Callable[[Path], Iterable[str]] | None = None,
    timestamp: int | None = None,
) -> Path:
    """Writes `natpy_compiler-<V>-py3-none-<platform_tag>.whl` into `out_dir` and returns its path.

    `stage_dir` is the tree `stage_package_contents` stages: `bin/` becomes `<name>.data/scripts/` (installed into the
    environment's `Scripts/`, `bin/` on POSIX) and everything else (`include/`, `lib/natpy/stdlib/`) becomes
    `<name>.data/data/` (installed over the environment's root). `V` is the PEP 440 form of `natpy_version_raw`, the
    `NATPY_VERSION` stamped into the binary. The wheel requires `natpy-stdlib==V` and, for each of `stdlib_extras`
    (the target extras of the stdlib's published variants), provides the same extra, which requires
    `natpy-stdlib[<extra>]==V`.

    `runtime_dll_candidates` are the runtime DLLs an LLVM-mingw build may need next to the executable (the list of
    builder/mingw_support.py, as files). Those the executable really imports are bundled: found by a recursive scan with
    `objdump -p` (`objdump`, else `llvm-objdump` / `objdump` on PATH, or `imports_of` in tests). Without any tool every
    candidate is bundled.
    """
    stage_dir = Path(stage_dir)
    version = version_from_git_describe(natpy_version_raw)
    if not re.fullmatch(r"[A-Za-z0-9_.]+", platform_tag) or platform_tag == "any":
        raise ValueError(f"invalid platform tag '{platform_tag}'")

    escaped = wheel_escape(COMPILER_DIST)
    data_dir = f"{escaped}-{version}.data"
    dist_info = f"{escaped}-{version}.dist-info"

    scripts: dict[str, Path] = {}
    bin_dir = stage_dir / "bin"
    if bin_dir.is_dir():
        for path in sorted(bin_dir.iterdir()):
            if path.is_file():
                scripts[path.name.lower()] = path
    executable = scripts.get("natpy.exe") or scripts.get("natpy")
    if executable is None:
        raise FileNotFoundError(f"no natpy executable in {bin_dir}")

    if runtime_dll_candidates:
        if imports_of is None:
            tool = objdump or shutil.which("llvm-objdump") or shutil.which("objdump")
            if tool is not None:
                imports_of = lambda binary, tool=tool: imported_dll_names(binary, tool)  # noqa: E731
        if imports_of is not None:
            dlls = select_runtime_dlls(executable, runtime_dll_candidates, imports_of)
        else:
            print("[wheel] no objdump found: bundling every mingw runtime DLL candidate", file=sys.stderr)
            dlls = list(runtime_dll_candidates)
        for dll in dlls:
            scripts.setdefault(dll.name.lower(), dll)

    payload = [_Member(f"{data_dir}/scripts/{path.name}", 0o755, source=path) for path in scripts.values()]
    for top in sorted(stage_dir.iterdir()):
        if top.name == "bin":
            continue
        if top.is_dir():
            payload += _tree_members(top, f"{data_dir}/data/{top.name}", 0o644)
        elif top.is_file():
            payload.append(_Member(f"{data_dir}/data/{top.name}", 0o644, source=top))

    extras = {
        extra: [f"{STDLIB_DIST}[{extra}]=={version}"]
        for extra in sorted({normalize_name(candidate) for candidate in stdlib_extras})
    }
    metadata = _render_metadata(
        name=COMPILER_DIST,
        version=version,
        summary=COMPILER_SUMMARY,
        license_expression=COMPILER_LICENSE,
        project_urls=COMPILER_URLS,
        requires_dist=[f"{STDLIB_DIST}=={version}"],
        extras=extras,
    )
    wheel_file = _render_wheel_file(f"natpy {version}", False, f"py3-none-{platform_tag}")
    filename = f"{escaped}-{version}-py3-none-{platform_tag}.whl"
    return _write_wheel_zip(Path(out_dir), filename, dist_info, payload, metadata, wheel_file, timestamp)


# ---------------------------------------------------------------------------------------------------------------
# The stdlib project: its variants, read straight from pyproject.toml
# ---------------------------------------------------------------------------------------------------------------

_SANITIZER_TOKENS = {"address": "asan", "undefined": "ubsan", "thread": "tsan"}


def read_stdlib_plan(pyproject: Path = STDLIB_PROJECT_DIR / "pyproject.toml") -> dict:
    """The variants of a NatPy library project as `natpy --list-variants` reports them, computed from the file itself
    (the target recipe a variant names, then its `inherits` chain over the base recipe, scalars replaced by the later
    layer). It exists to check `--list-variants` against (`stdlib-plan --natpy`) and to validate the stdlib's pyproject
    in the self-test; the build itself asks natpy. The recipes of the project come back as `recipes`: the names the
    umbrella wheel publishes (a recipe whose `publish` is not false)."""
    data = tomllib.loads(Path(pyproject).read_text(encoding="utf-8"))
    dist = normalize_name(data["project"]["name"])
    recipe = data["tool"]["natpy"]
    base = {key: value for key, value in recipe.items() if key not in ("variants", "recipes", "ci")}
    declared = recipe.get("variants", {})
    recipes = recipe.get("recipes", {})

    def variant_chain(name: str, trail: tuple[str, ...] = ()) -> list[dict]:
        """The declarations a variant builds on, root first."""
        if name in trail:
            raise ValueError(f"inherits cycle: {' -> '.join(trail + (name,))}")
        declaration = declared[name]
        parent = declaration.get("inherits")
        return (variant_chain(parent, trail + (name,)) if parent else []) + [declaration]

    def recipe_chain(name: str, trail: tuple[str, ...] = ()) -> list[dict]:
        """The declarations of a recipe, root first; a parent in another distribution is not read here."""
        if name in trail:
            raise ValueError(f"recipe inherits cycle: {' -> '.join(trail + (name,))}")
        if ":" in name:
            raise ValueError(f"recipe {name!r} belongs to another distribution")
        declaration = recipes[name]
        parent = declaration.get("inherits")
        return (recipe_chain(parent, trail + (name,)) if parent else []) + [declaration]

    def merged(name: str) -> tuple[dict, str]:
        chain = variant_chain(name)
        recipe_name = ""
        for declaration in chain:
            recipe_name = declaration.get("recipe", recipe_name)
        layers = dict(base)
        if recipe_name:
            for declaration in recipe_chain(recipe_name):
                layers.update({key: value for key, value in declaration.items() if key not in ("inherits", "publish")})
        for declaration in chain:
            layers.update({key: value for key, value in declaration.items() if key not in ("inherits", "recipe")})
        return layers, recipe_name

    variants = []
    for name in sorted(declared):
        settings, recipe_name = merged(name)
        flavor = f"o{settings.get('optimize', '0')}"
        if settings.get("lto", False):
            flavor += "-lto"
        tokens = sorted(_SANITIZER_TOKENS.get(sanitizer, sanitizer) for sanitizer in settings.get("sanitize", []))
        flavor += "".join(f"-{token}" for token in tokens)
        emit = settings.get("emit") or ("binary" if "main" in settings else "library")
        # shared-libraries.md: shared linkage is its own flavor, `-shared` last (src/driver/flavor.cpp flavor_id).
        if settings.get("linkage") == "shared" or emit == "shared":
            flavor += "-shared"
        extra = normalize_name(settings["target"])
        # `wheel-group`: the variants of a target that share it are packed together, the shared twins apart.
        group = settings.get("wheel-group") if settings.get("publish", True) else None
        if group is None:
            payload = flavor
        else:
            payload = "-".join(part for part in (group, "shared" if flavor.endswith("-shared") else "") if part)
        variants.append(
            {
                "name": name,
                "target": settings["target"],
                "extra": extra,
                "flavor_extra": normalize_name(f"{extra}-{flavor}") if emit == "library" else "",
                "emit": emit,
                "flavor": flavor,
                "publish": bool(settings.get("publish", True)),
                "ci_label": settings.get("ci-label", ""),
                "dist": normalize_name("-".join(part for part in (dist, extra, payload) if part)),
                "recipe": recipe_name,
            }
        )
    return {
        "dist": dist,
        "extras": sorted({v["extra"] for v in variants if v["publish"]}),
        "flavor_extras": sorted({v["flavor_extra"] for v in variants if v["publish"] and v["flavor_extra"]}),
        "recipes": sorted(name for name, declaration in recipes.items() if declaration.get("publish", True)),
        "variants": variants,
    }


def compare_stdlib_plan(expected: Mapping, natpy_listing: Mapping) -> list[str]:
    """The differences between `read_stdlib_plan` and the document `natpy --list-variants` printed (empty = equal)."""
    differences = []
    ours = {v["name"]: v for v in expected["variants"]}
    theirs = {v["name"]: v for v in natpy_listing.get("variants", [])}
    for name in sorted(ours.keys() - theirs.keys()):
        differences.append(f"variant {name} is missing from natpy's listing")
    for name in sorted(theirs.keys() - ours.keys()):
        differences.append(f"natpy lists the variant {name}, which pyproject.toml does not declare")
    for name in sorted(ours.keys() & theirs.keys()):
        for key in ("target", "extra", "flavor_extra", "emit", "flavor", "publish", "dist", "recipe"):
            if ours[name][key] != theirs[name].get(key):
                differences.append(
                    f"variant {name}: {key} is {theirs[name].get(key)!r} in natpy, {ours[name][key]!r} here"
                )
    natpy_extras = sorted(natpy_listing.get("project", {}).get("extras", []))
    if natpy_extras != expected["extras"]:
        differences.append(f"project extras are {natpy_extras} in natpy, {expected['extras']} here")
    natpy_recipes = sorted(natpy_listing.get("project", {}).get("recipes", []))
    if natpy_recipes != expected["recipes"]:
        differences.append(f"published recipes are {natpy_recipes} in natpy, {expected['recipes']} here")
    natpy_flavor_extras = sorted(natpy_listing.get("project", {}).get("flavor_extras", []))
    if natpy_flavor_extras != expected["flavor_extras"]:
        differences.append(f"project flavor extras are {natpy_flavor_extras} in natpy, {expected['flavor_extras']} here")
    return differences


# The stdlib targets a build leg produces besides the host triple of its toolchain.
STDLIB_LEG_ALIASES: Mapping[str, tuple[str, ...]] = {
    # The browser is compiled by an Emscripten the leg fetches (EMSCRIPTEN_TARGETS), not by its LLVM-mingw.
    "windows-x86_64-gnu": ("web-wasm32",),
    # iOS is cross-compiled by the macOS leg's Apple Clang against the iPhoneOS / iPhoneSimulator SDKs of Xcode.
    "macos-universal": ("ios-arm64", "ios-simulator-arm64"),
    # Android is compiled by the NDK the leg fetches (NDK_TARGETS); a Linux machine can run what comes out.
    "linux-x86_64": ("android-arm64-v8a", "android-x86_64"),
}


# The Apple SDK an iOS target of the stdlib project compiles against: target -> (the environment variable its variants
# read through `${NAME:-<default Xcode path>}`, the `xcrun --sdk` name). The build resolves the path with xcrun, so
# an Xcode that is not at /Applications/Xcode.app (or whose command-line tools are selected) still works.
APPLE_SDK_VARIABLES: Mapping[str, tuple[str, str]] = {
    "ios-arm64": ("IOS_SDK", "iphoneos"),
    "ios-simulator-arm64": ("IOS_SIMULATOR_SDK", "iphonesimulator"),
}


# The stdlib targets whose recipe names its own compiler (`em++` and `emar`, looked up on PATH): a leg builds them
# with the Emscripten SDK of builder/emscripten_support.py instead of handing its own `--cxx`/`--ar` over.
EMSCRIPTEN_TARGETS: frozenset[str] = frozenset({"web-wasm32"})

# Those whose recipe takes its compiler from the NDK of builder/ndk_support.py, through `NDK_BIN`.
NDK_TARGETS: frozenset[str] = frozenset({"android-arm64-v8a", "android-x86_64"})


def stdlib_leg_targets(host: str) -> set[str]:
    """The `target`s of the stdlib variants the leg whose toolchain's host triple is `host` builds."""
    return {host, *STDLIB_LEG_ALIASES.get(host, ())}


def stdlib_variants_for_leg(listing: Mapping, host: str) -> list[str]:
    """The names of the published variants in a `natpy --list-variants` document that the leg of `host` builds."""
    targets = stdlib_leg_targets(host)
    return [variant["name"] for variant in listing["variants"] if variant["publish"] and variant["target"] in targets]


def stdlib_payload_groups(
    listing: Mapping, names: Sequence[str], selected: Sequence[str]
) -> list[tuple[list[str], bool]]:
    """The `selected` variants by the payload that packs them, in the order of `names` (all the variants the leg
    builds), each with whether they are everything the payload holds."""
    dist_of = {variant["name"]: variant["dist"] for variant in listing["variants"]}
    groups: dict[str, list[str]] = {}
    for name in names:
        groups.setdefault(dist_of[name], []).append(name)
    chosen = [([name for name in members if name in selected], members) for members in groups.values()]
    return [(some, some == members) for some, members in chosen if some]


def natpy_list_variants(natpy: str | Path, project_dir: Path = STDLIB_PROJECT_DIR) -> dict:
    """`natpy --project <project_dir> --list-variants`, parsed."""
    result = subprocess.run(
        [str(natpy), "--project", str(project_dir), "--list-variants"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=REPO_ROOT,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"natpy --project {project_dir} --list-variants failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    return json.loads(result.stdout)


# ---------------------------------------------------------------------------------------------------------------
# The release gate
# ---------------------------------------------------------------------------------------------------------------


def _wheel_metadata(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", name)]
        if len(names) != 1:
            raise ValueError(f"{path.name} holds {len(names)} METADATA files")
        return archive.read(names[0]).decode("utf-8")


def _wheel_filename_parts(path: Path) -> tuple[str, str]:
    """(distribution, version) from `<dist>-<version>-<python>-<abi>-<platform>.whl`."""
    parts = path.name[: -len(".whl")].split("-")
    if not path.name.endswith(".whl") or len(parts) < 5:
        raise ValueError(f"{path.name} is not a wheel file name")
    return parts[0], parts[1]


_REQUIRES_DIST = re.compile(
    r"^Requires-Dist:\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?P<extras>\[[^\]]*\])?\s*(?P<spec>[^;]*?)\s*(?:;.*)?$"
)


def _requirements(metadata: str) -> list[tuple[str, str, str]]:
    """(name, extras, specifier) of every `Requires-Dist` header."""
    found = []
    for line in metadata.splitlines():
        match = _REQUIRES_DIST.match(line)
        if match:
            found.append((match["name"], match["extras"] or "", match["spec"]))
    return found


def _provides_extras(metadata: str) -> set[str]:
    return {normalize_name(extra) for extra in re.findall(r"^Provides-Extra:\s*(\S+)\s*$", metadata, re.MULTILINE)}


def _expand(patterns: Iterable[str]) -> list[Path]:
    return sorted({Path(match) for pattern in patterns for match in glob.glob(pattern)})


# Names of what is built against a licensed console SDK (the Microsoft GDK, the PlayStation and Switch SDKs). A release
# never carries one, whatever `publish` says in the stdlib project.
_CONSOLE_NAME = re.compile(r"(?:^|[-_])(?:xbox|gdk|gxdk|playstation|ps[45]|switch|nx)(?:[-_]|$)", re.IGNORECASE)


def console_names(names: Iterable[str]) -> list[str]:
    """Those of `names` (targets, extras, recipes, distributions, wheel files) that belong to a console SDK, sorted."""
    return sorted({name for name in names if _CONSOLE_NAME.search(name)})


def _umbrella_recipe_problems(umbrella: Path, version: str, names: Sequence[str]) -> list[str]:
    """The `natpy-stdlib` umbrella carries `lib/natpy/recipes/natpy-stdlib.toml` for this release and its marker lists
    exactly the recipes the stdlib project publishes (project-config.md section 12)."""
    base = f"{wheel_escape(STDLIB_DIST)}-{version}.data/data/lib/natpy"
    recipe_member, marker_member = f"{base}/recipes/{STDLIB_DIST}.toml", f"{base}/dists/{STDLIB_DIST}.json"
    problems: list[str] = []
    try:
        with zipfile.ZipFile(umbrella) as archive:
            members = set(archive.namelist())
            if marker_member not in members:
                problems.append(f"{umbrella.name}: no marker {marker_member}")
            else:
                listed = json.loads(archive.read(marker_member).decode("utf-8")).get("recipes")
                if listed != list(names):
                    problems.append(
                        f"{umbrella.name}: the marker lists the recipes {listed}, but the project publishes {list(names)}"
                    )
            if recipe_member not in members:
                problems.append(f"{umbrella.name}: no recipe file {recipe_member}")
            else:
                document = tomllib.loads(archive.read(recipe_member).decode("utf-8"))
                header = document.get("natpy-recipes", {})
                for key, expected in (
                    ("schema-version", 1),
                    ("dist", STDLIB_DIST),
                    ("version", version),
                    ("natpy-version", version),
                ):
                    if header.get(key) != expected:
                        problems.append(
                            f"{umbrella.name}: the recipe file's {key} is {header.get(key)!r}, expected {expected!r}"
                        )
                held = sorted(document.get("recipes", {}))
                if consoles := console_names(held):
                    problems.append(f"{umbrella.name}: it carries the console recipes {consoles}")
                if held != sorted(names):
                    problems.append(
                        f"{umbrella.name}: the recipe file holds {held}, but the project publishes {list(names)}"
                    )
    except (ValueError, OSError, zipfile.BadZipFile) as error:  # TOML and JSON decode errors are ValueErrors
        problems.append(f"{umbrella.name}: the recipes cannot be read: {error}")
    return problems


def check_release(
    tag: str,
    compiler_wheels: Iterable[str],
    umbrella_wheels: Iterable[str],
    published_lists: Iterable[str],
    recipes: Sequence[str] | None = None,
) -> list[str]:
    """The checks before the `natpy-stdlib` umbrella and the compiler wheels are published; returns the problems.

    - every wheel's version, in its file name and in its METADATA, is the PEP 440 version of the git tag (a leading
      `v` removed) and public (no local segment);
    - every compiler wheel requires `natpy-stdlib==<that version>` and provides exactly the extras the umbrella
      provides (the compiler wheel is written here, the umbrella by natpy: the two must agree on the targets);
    - every stdlib payload the umbrella requires was published by some leg: it is named in one of the
      `published_lists` (text files with one payload wheel file name per line), so the umbrella, which goes out last,
      never points at a payload that does not exist;
    - the umbrella carries the recipe file of the stdlib for this release, and its marker lists exactly the recipes
      the stdlib project publishes (`recipes`; default: the ones `read_stdlib_plan` finds in its pyproject.toml);
    - nothing built against a console SDK is in the release: no payload, extra, requirement or recipe (`console_names`).
    """
    problems: list[str] = []
    try:
        expected = version_from_git_describe(tag)
    except ValueError as error:
        return [f"the tag '{tag}' is not a version: {error}"]
    if "+" in expected:
        problems.append(f"the tag '{tag}' maps to '{expected}', which has a local segment and cannot be published")

    compilers = _expand(compiler_wheels)
    umbrellas = _expand(umbrella_wheels)
    if not compilers:
        problems.append("no compiler wheel found")
    if len(umbrellas) != 1:
        problems.append(f"expected exactly one natpy-stdlib umbrella wheel, found {len(umbrellas)}")

    metadata_of: dict[Path, str] = {}
    for path in compilers + umbrellas:
        try:
            _, filename_version = _wheel_filename_parts(path)
            metadata = _wheel_metadata(path)
        except (ValueError, OSError, zipfile.BadZipFile) as error:
            problems.append(f"{path}: {error}")
            continue
        metadata_of[path] = metadata
        header = re.search(r"^Version:\s*(\S+)\s*$", metadata, re.MULTILINE)
        metadata_version = header.group(1) if header else ""
        if filename_version != expected or metadata_version != expected:
            problems.append(
                f"{path.name}: version is {filename_version} in the file name and {metadata_version or '?'} in "
                f"METADATA, but the tag '{tag}' is {expected}"
            )
        if path in compilers and (STDLIB_DIST, "", f"=={expected}") not in [
            (normalize_name(n), e, s) for n, e, s in _requirements(metadata)
        ]:
            problems.append(f"{path.name}: it does not require {STDLIB_DIST}=={expected}")

    published: set[str] = set()
    for list_path in _expand(published_lists):
        for line in list_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                published.add(os.path.basename(line))
    if not published:
        problems.append("no stdlib payload wheel is recorded as published")
    if consoles := console_names(published):
        problems.append(f"console payloads must not be distributed: {consoles}")
    for path, metadata in metadata_of.items():
        named = _provides_extras(metadata) | {name for name, _extras, _spec in _requirements(metadata)}
        if consoles := console_names(named):
            problems.append(f"{path.name}: it names the console targets {consoles}")

    if len(umbrellas) == 1 and umbrellas[0] in metadata_of:
        umbrella, umbrella_metadata = umbrellas[0], metadata_of[umbrellas[0]]
        problems += _umbrella_recipe_problems(
            umbrella, expected, sorted(read_stdlib_plan()["recipes"] if recipes is None else recipes)
        )
        umbrella_extras = _provides_extras(umbrella_metadata)
        for path in compilers:
            if path in metadata_of and _provides_extras(metadata_of[path]) != umbrella_extras:
                problems.append(
                    f"{path.name} provides the extras {sorted(_provides_extras(metadata_of[path]))}, but "
                    f"{umbrella.name} provides {sorted(umbrella_extras)}"
                )
        payloads = [
            (name, spec[2:])
            for name, extras, spec in sorted(
                set(_requirements(umbrella_metadata))
            )  # a payload is required by its target extra and again by its flavor extra
            if normalize_name(name).startswith(STDLIB_DIST + "-") and not extras and spec.startswith("==")
        ]
        if not payloads:
            problems.append(f"{umbrella.name} requires no stdlib payload wheel")
        for name, payload_version in payloads:
            wheel_name = f"{wheel_escape(name)}-{payload_version}-py3-none-any.whl"
            if payload_version != expected:
                problems.append(f"{umbrella.name} requires {name}=={payload_version}, but the release is {expected}")
            if wheel_name not in published:
                problems.append(f"{umbrella.name} requires {name}, but no leg published {wheel_name}")
    return problems


# ---------------------------------------------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------------------------------------------


class _Checks:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.count = 0

    def check(self, condition: object, message: str) -> bool:
        self.count += 1
        if not condition:
            self.failures.append(message)
        return bool(condition)

    def eq(self, actual: object, expected: object, message: str) -> bool:
        return self.check(actual == expected, f"{message}: got {actual!r}, expected {expected!r}")

    def raises(self, exception: type[BaseException], call: Callable[[], object], message: str) -> bool:
        try:
            call()
        except exception:
            self.count += 1
            return True
        except BaseException as error:  # noqa: BLE001
            return self.check(False, f"{message}: raised {type(error).__name__}: {error}")
        return self.check(False, f"{message}: raised nothing")


def _canonical(text: str) -> str:
    try:
        return format_version(parse_version(text))
    except ValueError:
        return "<invalid>"


def _describe(text: str) -> str:
    try:
        return version_from_git_describe(text)
    except ValueError:
        return "<error>"


def _selftest_versions(t: _Checks) -> None:
    # The vectors shared with src/package/pep.cpp.
    vectors = 0
    for line in VECTORS_PATH.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 2:
            t.check(False, f"malformed vector line: {line!r}")
            continue
        actual = _describe(fields[0])
        t.eq(actual, fields[1], f"version_from_git_describe({fields[0]!r})")
        t.eq(_canonical(fields[1]), fields[1], f"{fields[1]!r} is a canonical PEP 440 version")
        vectors += 1
    t.check(vectors >= 30, f"only {vectors} vectors were read from {VECTORS_PATH}")

    # The cases of tests/unit/package_test.cpp (canonical spellings, rejected texts, more describe shapes).
    for text, canonical in (
        ("1.2.0", "1.2.0"),
        ("1.0.0rc1", "1.0.0rc1"),
        ("2!1.0.post3.dev4+ubuntu.1", "2!1.0.post3.dev4+ubuntu.1"),
        ("0+unknown", "0+unknown"),
        ("V1.0RC1", "1.0rc1"),
        ("v1.0.0-RC1", "1.0.0rc1"),
        ("1.0-alpha.2", "1.0a2"),
        ("1.0-beta", "1.0b0"),
        ("1.0c1", "1.0rc1"),
        ("1.0preview2", "1.0rc2"),
        ("1.0.post", "1.0.post0"),
        ("1.0-1", "1.0.post1"),
        ("1.0_rev2", "1.0.post2"),
        ("1.0r3", "1.0.post3"),
        ("1.0.dev", "1.0.dev0"),
        ("1.0a1.post2.dev3", "1.0a1.post2.dev3"),
        ("1.0+Ubuntu_1", "1.0+ubuntu.1"),
        ("1.0+005.abc", "1.0+5.abc"),
        ("  1.0 ", "1.0"),
        ("01.002", "1.2"),
        ("0!1.0", "1.0"),
        ("1.0.0.0", "1.0.0.0"),
    ):
        t.eq(_canonical(text), canonical, f"canonical form of {text!r}")
    for bad in (
        "",
        "abc",
        "1.",
        "1..0",
        "1.0+",
        "1.0+a..b",
        "1.0 foo",
        "1.0.dev1.post2",
        "1.0a1a2",
        "99999999999999999999999.0",
        "v",
        "vv1.0",
        "1.0+a_",
        "!1.0",
        "1!",
        "1.0-",
    ):
        t.eq(_canonical(bad), "<invalid>", f"{bad!r} is not a version")
    for text, expected in (
        ("v1.0.dev1-5-gabc1234", "1.0.dev1+d5.gabc1234"),
        ("v1.1-88-geb61997\n", "1.1.post88+geb61997"),
        ("  v1.1 ", "1.1"),
        ("1234567", "0+g1234567"),
        ("123456", "123456"),
        ("abc1", "0+gabc1"),
        ("v1234567", "1234567"),
        ("v1.0-rc1-7-gabcdef0", "1.0rc1.post7+gabcdef0"),
        ("v1.0+g5-3-gabc1234", "1.0.post3+g5.gabc1234"),
        ("12345678901234567890123456789012345678", "0+g12345678901234567890123456789012345678"),
    ):
        t.eq(_describe(text), expected, f"version_from_git_describe({text!r})")
    for bad in ("release-final-3-gabc1234", "vlatest", "", "-dirty", "v1.0-g1234567", "-gabc1234"):
        t.eq(_describe(bad), "<error>", f"{bad!r} has no PEP 440 version")
    try:
        version_from_git_describe("release-final-3-gabc1234")
    except ValueError as error:
        t.check("release-final" in str(error), f"the error names the tag: {error}")

    for name, normalized in (
        ("My_Lib.Core", "my-lib-core"),
        ("a--b__c..d", "a-b-c-d"),
        ("NatPy_Stdlib", "natpy-stdlib"),
        ("windows-x86_64-msvc", "windows-x86-64-msvc"),
        ("gdk.x64", "gdk-x64"),
        ("", ""),
    ):
        t.eq(normalize_name(name), normalized, f"normalize_name({name!r})")
    t.eq(
        wheel_escape("natpy-stdlib-windows-x86-64-msvc-o3-lto"),
        "natpy_stdlib_windows_x86_64_msvc_o3_lto",
        "wheel_escape",
    )


def _fake_macho(cpu_type: int, minos: tuple[int, int], *, old_command: bool = False) -> bytes:
    """A 64-bit Mach-O header with one load command declaring the minimum macOS version."""
    encoded = (minos[0] << 16) | (minos[1] << 8)
    if old_command:
        command = struct.pack("<4I", _LC_VERSION_MIN_MACOSX, 16, encoded, 0)
    else:
        command = struct.pack("<6I", _LC_BUILD_VERSION, 24, _PLATFORM_MACOS, encoded, 0, 0)
    header = struct.pack("<8I", 0xFEEDFACF, cpu_type, 0, 2, 1, len(command), 0, 0)
    return header + command


def _fat(*slices: bytes) -> bytes:
    """A fat container: the slices at 16 KiB boundaries."""
    out = bytearray(struct.pack(">II", 0xCAFEBABE, len(slices)))
    offset = 0x4000
    records = []
    for blob in slices:
        (cpu_type,) = struct.unpack_from("<i", blob, 4)
        records.append(struct.pack(">iiIII", cpu_type, 0, offset, len(blob), 14))
        offset += 0x4000
    out += b"".join(records)
    for index, blob in enumerate(slices):
        out += b"\0" * (0x4000 * (index + 1) - len(out)) + blob
    return bytes(out)


def _selftest_macho(t: _Checks, scratch: Path) -> None:
    scratch.mkdir(parents=True, exist_ok=True)
    x86_64, arm64 = 0x01000007, 0x0100000C
    cases = {
        "universal": (_fat(_fake_macho(x86_64, (11, 0)), _fake_macho(arm64, (11, 0))), "macosx_11_0_universal2"),
        "mixed minimums": (_fat(_fake_macho(x86_64, (10, 15)), _fake_macho(arm64, (12, 3))), "macosx_12_0_universal2"),
        "thin arm64": (_fake_macho(arm64, (14, 2)), "macosx_14_0_arm64"),
        "thin x86_64, old command": (_fake_macho(x86_64, (10, 13), old_command=True), "macosx_10_13_x86_64"),
    }
    for label, (blob, tag) in cases.items():
        path = scratch / f"macho-{label.replace(' ', '-').replace(',', '')}"
        path.write_bytes(blob)
        t.eq(macos_platform_tag(path), tag, f"macos_platform_tag of a {label} binary")
    garbage = scratch / "not-a-macho"
    garbage.write_bytes(b"MZ" + bytes(100))
    t.raises(ValueError, lambda: macos_platform_tag(garbage), "a PE file has no macOS platform tag")
    # A slice without a version command is refused rather than guessed.
    bare = scratch / "no-version"
    bare.write_bytes(struct.pack("<8I", 0xFEEDFACF, arm64, 0, 2, 0, 0, 0, 0))
    t.raises(ValueError, lambda: macos_platform_tag(bare), "a slice without LC_BUILD_VERSION")


def _record_rows(archive: zipfile.ZipFile, dist_info: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(archive.read(f"{dist_info}/RECORD").decode("utf-8"))))


def _verify_record(t: _Checks, archive: zipfile.ZipFile, dist_info: str) -> None:
    rows = _record_rows(archive, dist_info)
    names = archive.namelist()
    t.eq([row[0] for row in rows], names, "RECORD lists every entry in archive order")
    t.eq(rows[-1], [f"{dist_info}/RECORD", "", ""], "RECORD ends with its own line")
    for row in rows[:-1]:
        content = archive.read(row[0])
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode("ascii")
        t.eq(row[1], f"sha256={digest}", f"RECORD hash of {row[0]}")
        t.eq(row[2], str(len(content)), f"RECORD size of {row[0]}")


def _make_stage(root: Path, *, exe_name: str) -> Path:
    stage = root / "stage"
    files = {
        f"bin/{exe_name}": b"MZ-natpy" * 64,
        "include/natpy_rt/object.h": b"// object\n",
        "include/sgcl/gc.h": b"// gc\n",
        "include/miniz.h": b"// miniz\n",
        "lib/natpy/stdlib/natpy_stdlib-v1.1+o3-lto.natpylib/natpylib-manifest.json": b'{"name": "natpy_stdlib"}\n',
        "lib/natpy/stdlib/natpy_stdlib-v1.1+o3-lto.natpylib/lib/windows-x86_64-gnu/gc/libnatpy_stdlib.a": bytes(
            range(256)
        )
        * 300,
    }
    for relative, content in files.items():
        path = stage / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return stage


def _selftest_compiler_wheel(t: _Checks, scratch: Path) -> Path:
    saved_epoch = os.environ.pop("SOURCE_DATE_EPOCH", None)
    try:
        stage = _make_stage(scratch / "win", exe_name="natpy.exe")
        dll_dir = scratch / "win" / "dlls"
        dll_dir.mkdir()
        candidates = []
        for name in (
            "libc++.dll",
            "libomp.dll",
            "libunwind.dll",
            "libwinpthread-1.dll",
            "libclang_rt.asan_dynamic-x86_64.dll",
        ):
            (dll_dir / name).write_bytes(b"MZ-" + name.encode())
            candidates.append(dll_dir / name)
        imports = {
            "natpy.exe": ["KERNEL32.dll", "LIBC++.dll", "libwinpthread-1.dll"],
            "libc++.dll": ["libunwind.dll", "KERNEL32.dll"],
        }
        fake_imports = lambda binary: imports.get(binary.name, [])  # noqa: E731
        extras = [
            "windows-x86_64-gnu",
            "macos-universal",
            "windows-x86-64-msvc",
            "Windows_x86_64.gnu",
            "windows-x86-64-gnu-o3-lto",
        ]

        # Which runtime DLLs are selected, with a fake import graph (the real scan is checked below).
        selected = select_runtime_dlls(stage / "bin" / "natpy.exe", candidates, fake_imports)
        t.eq(
            [p.name for p in selected],
            ["libc++.dll", "libunwind.dll", "libwinpthread-1.dll"],
            "recursive DLL selection",
        )

        raw_version = "v1.1-98-ge74ab12"
        wheel = build_compiler_wheel(
            stage,
            scratch / "out1",
            raw_version,
            "win_amd64",
            extras,
            runtime_dll_candidates=candidates,
            imports_of=fake_imports,
        )
        version = "1.1.post98+ge74ab12"
        dist_info, data = f"natpy_compiler-{version}.dist-info", f"natpy_compiler-{version}.data"
        t.eq(wheel.name, f"natpy_compiler-{version}-py3-none-win_amd64.whl", "compiler wheel file name")
        with zipfile.ZipFile(wheel) as archive:
            t.check(archive.testzip() is None, "the zip is intact")
            names = archive.namelist()
            payload = names[:-3]
            t.eq(
                names[-3:],
                [f"{dist_info}/METADATA", f"{dist_info}/WHEEL", f"{dist_info}/RECORD"],
                ".dist-info comes last",
            )
            t.eq(payload, sorted(payload, key=lambda n: n.encode()), "payload entries are sorted")
            t.check(not any(n.endswith("/") for n in names), "no directory entries")
            t.eq(
                sorted(n for n in payload if "/scripts/" in n),
                [f"{data}/scripts/{n}" for n in ("libc++.dll", "libunwind.dll", "libwinpthread-1.dll", "natpy.exe")],
                "scripts hold the executable and the DLLs it imports",
            )
            for expected in (
                f"{data}/data/include/natpy_rt/object.h",
                f"{data}/data/include/sgcl/gc.h",
                f"{data}/data/include/miniz.h",
                f"{data}/data/lib/natpy/stdlib/natpy_stdlib-v1.1+o3-lto.natpylib/natpylib-manifest.json",
            ):
                t.check(expected in names, f"{expected} is in the wheel")
            for info in archive.infolist():
                is_script = "/scripts/" in info.filename
                t.eq(bool((info.external_attr >> 16) & 0o111), is_script, f"execute bits of {info.filename}")
                t.eq(info.date_time, (1980, 1, 1, 0, 0, 0), f"timestamp of {info.filename}")
                t.eq(info.compress_type, zipfile.ZIP_DEFLATED, f"compression of {info.filename}")
            _verify_record(t, archive, dist_info)
            t.eq(
                archive.read(f"{dist_info}/WHEEL").decode(),
                f"Wheel-Version: 1.0\nGenerator: natpy {version}\nRoot-Is-Purelib: false\nTag: py3-none-win_amd64\n",
                "WHEEL",
            )
            metadata = archive.read(f"{dist_info}/METADATA").decode()
            expected_metadata = (
                "Metadata-Version: 2.4\nName: natpy-compiler\n"
                f"Version: {version}\n"
                f"Summary: {COMPILER_SUMMARY}\n"
                f"License-Expression: {COMPILER_LICENSE}\n"
                "Project-URL: Repository, https://github.com/guayacan-studio/natpy\n"
                f"Requires-Dist: natpy-stdlib=={version}\n"
            )
            for extra in ("macos-universal", "windows-x86-64-gnu", "windows-x86-64-gnu-o3-lto", "windows-x86-64-msvc"):
                expected_metadata += (
                    f'Provides-Extra: {extra}\nRequires-Dist: natpy-stdlib[{extra}]=={version}; extra == "{extra}"\n'
                )
            t.eq(metadata, expected_metadata, "METADATA")
            t.check("\r" not in metadata, "METADATA has LF line endings only")

        # Determinism: the same inputs give the same bytes; SOURCE_DATE_EPOCH and an explicit timestamp change only
        # the entry time.
        again = build_compiler_wheel(
            stage,
            scratch / "out2",
            raw_version,
            "win_amd64",
            extras,
            runtime_dll_candidates=candidates,
            imports_of=fake_imports,
        )
        t.check(wheel.read_bytes() == again.read_bytes(), "two builds of the same inputs are byte-identical")
        os.environ["SOURCE_DATE_EPOCH"] = "1700000000"
        try:
            stamped = build_compiler_wheel(
                stage, scratch / "out3", raw_version, "win_amd64", extras, imports_of=fake_imports
            )
        finally:
            del os.environ["SOURCE_DATE_EPOCH"]
        with zipfile.ZipFile(stamped) as archive:
            t.eq(
                {i.date_time for i in archive.infolist()},
                {(2023, 11, 14, 22, 13, 20)},
                "SOURCE_DATE_EPOCH is the entry time",
            )
            t.eq(
                len([n for n in archive.namelist() if "/scripts/" in n]),
                1,
                "no candidates: only the executable is a script",
            )
        early = build_compiler_wheel(stage, scratch / "out4", raw_version, "win_amd64", [], timestamp=0)
        with zipfile.ZipFile(early) as archive:
            t.eq(
                {i.date_time for i in archive.infolist()}, {(1980, 1, 1, 0, 0, 0)}, "a time before 1980 clamps to 1980"
            )
            t.check(
                "Provides-Extra" not in archive.read(f"{dist_info}/METADATA").decode(),
                "no extras without stdlib targets",
            )

        # Without any objdump every candidate is bundled; an unknown version or a bad tag is refused.
        saved_path = os.environ["PATH"]
        os.environ["PATH"] = str(scratch)
        try:
            with contextlib.redirect_stderr(io.StringIO()) as warning:
                fallback = build_compiler_wheel(
                    stage, scratch / "out5", raw_version, "win_amd64", [], runtime_dll_candidates=candidates
                )
            t.check("no objdump found" in warning.getvalue(), "the missing objdump is reported")
        finally:
            os.environ["PATH"] = saved_path
        with zipfile.ZipFile(fallback) as archive:
            t.eq(
                len([n for n in archive.namelist() if "/scripts/" in n]),
                6,
                "without objdump all candidates are bundled",
            )
        t.raises(
            ValueError,
            lambda: build_compiler_wheel(stage, scratch / "bad", "not-a-version", "win_amd64", []),
            "bad version",
        )
        t.raises(
            ValueError, lambda: build_compiler_wheel(stage, scratch / "bad", raw_version, "any", []), "platform tag any"
        )

        # The macOS shape: the executable has no extension and nothing else is a script.
        mac_stage = _make_stage(scratch / "mac", exe_name="natpy")
        mac = build_compiler_wheel(mac_stage, scratch / "out6", "v1.1", "macosx_11_0_universal2", ["macos-universal"])
        t.eq(mac.name, "natpy_compiler-1.1-py3-none-macosx_11_0_universal2.whl", "macOS wheel file name")
        with zipfile.ZipFile(mac) as archive:
            t.check("natpy_compiler-1.1.data/scripts/natpy" in archive.namelist(), "the macOS executable is a script")
            t.check(
                b"Tag: py3-none-macosx_11_0_universal2" in archive.read("natpy_compiler-1.1.dist-info/WHEEL"), "macOS WHEEL tag"
            )
        return wheel
    finally:
        if saved_epoch is not None:
            os.environ["SOURCE_DATE_EPOCH"] = saved_epoch


_LLVM_OBJDUMP_SAMPLE = """\
libc++.dll:\tfile format coff-x86-64

Export Table:
 Ordinal base: 1
 DLL name: libc++.dll
 Ordinal      RVA  Name

The Import Tables:
 lookup 00178f94 time 00000000 fwd 00000000 name 0017b1a2 addr 0017aaa4

    DLL Name: libunwind.dll
    Hint/Ord Name
    <none>  _Unwind_Resume

 lookup 00178fa4 time 00000000 fwd 00000000 name 0017b2f6 addr 0017aab4

    DLL Name: KERNEL32.dll
"""
_GNU_OBJDUMP_SAMPLE = """\
natpy.exe:     file format pei-x86-64

The Import Tables (interpreted .idata section contents)
 vma:            Hint    Time      Forward  DLL       First
                 Table   Stamp     Chain    Name      Thunk
 00041000        00041118 00000000 00000000 000413f2 00041208

\tDLL Name: libc++.dll
\tvma:  Hint/Ord Member-Name Bound-To

\tDLL Name: KERNEL32.dll
"""


def _selftest_objdump(t: _Checks) -> None:
    """The import scan reads the `DLL Name:` lines of both objdump flavors and leaves the export table's name out; with
    a real objdump on a Windows host it also finds the imports of this interpreter."""
    t.eq(parse_imported_dll_names(_LLVM_OBJDUMP_SAMPLE), ["libunwind.dll", "KERNEL32.dll"], "llvm-objdump -p imports")
    t.eq(parse_imported_dll_names(_GNU_OBJDUMP_SAMPLE), ["libc++.dll", "KERNEL32.dll"], "objdump -p imports")
    tool = shutil.which("llvm-objdump") or shutil.which("objdump")
    if tool is None or os.name != "nt":
        print("wheel_support: self-test: no objdump on a Windows host, skipping the real import scan")
        return
    try:
        names = [name.lower() for name in imported_dll_names(Path(sys.executable), tool)]
    except (RuntimeError, OSError) as error:
        # An interpreter objdump cannot read (an app execution alias, say) is not a defect of the scan.
        print(f"wheel_support: self-test: skipping the real import scan ({error})")
        return
    t.check(
        any(name.startswith(("kernel32", "api-ms-win-crt")) or name.startswith("python") for name in names),
        f"objdump -p lists the imports of python.exe: {names[:5]}",
    )
    t.check(
        not any(name == Path(sys.executable).name.lower() for name in names),
        "the export-table self-name is not an import",
    )


def _fake_recipe_members(
    version: str,
    names: Sequence[str],
    *,
    with_file: bool = True,
    with_marker: bool = True,
    marker_names: Sequence[str] | None = None,
    natpy_version: str | None = None,
    text: str | None = None,
) -> list[_Member]:
    """The recipe file and the marker the `natpy-stdlib` umbrella carries, as natpy writes them (shortened)."""
    base = f"{wheel_escape(STDLIB_DIST)}-{version}.data/data/lib/natpy"
    members: list[_Member] = []
    if with_marker:
        marker = {"schema_version": 1, "dist": STDLIB_DIST, "version": version, "recipes": list(marker_names or names)}
        members.append(_Member(f"{base}/dists/{STDLIB_DIST}.json", 0o644, data=(json.dumps(marker) + "\n").encode()))
    if with_file:
        body = (
            "[natpy-recipes]\nschema-version = 1\n"
            f'dist = "{STDLIB_DIST}"\nversion = "{version}"\nnatpy-version = "{natpy_version or version}"\n'
            + "".join(f'\n[recipes.{name}]\ntarget = "{name}"\n' for name in names)
        )
        members.append(_Member(f"{base}/recipes/{STDLIB_DIST}.toml", 0o644, data=(text or body).encode()))
    return members


def _selftest_release_gate(t: _Checks, scratch: Path) -> None:
    release = scratch / "release"
    stage_dir = release / "stage"
    stage_dir.mkdir(parents=True)
    (stage_dir / "bin").mkdir()
    (stage_dir / "bin" / "natpy.exe").write_bytes(b"MZ")
    dist = release / "dist"
    targets = ["windows-x86-64-gnu", "macos-universal"]
    flavors = ("o0", "o3-lto")
    # The umbrella provides a target extra per target and a flavor extra (`<target>-<flavor>`) per payload; the compiler
    # wheels provide the same set.
    extras = targets + [f"{target}-{flavor}" for target in targets for flavor in flavors]
    win = build_compiler_wheel(stage_dir, dist, "v1.2.0", "win_amd64", extras)
    mac = build_compiler_wheel(stage_dir, dist, "v1.2.0", "macosx_11_0_universal2", extras)

    payloads = [f"natpy-stdlib-{target}-{flavor}" for target in targets for flavor in flavors]
    metadata = "Metadata-Version: 2.4\nName: natpy-stdlib\nVersion: 1.2.0\n"
    for target in targets:
        metadata += f"Provides-Extra: {target}\n"
        for flavor in flavors:
            metadata += f'Requires-Dist: natpy-stdlib-{target}-{flavor}==1.2.0; extra == "{target}"\n'
        metadata += f'Requires-Dist: natpy-stdlib[{target}]==1.2.0; extra == "{target}"\n'
        for flavor in flavors:
            flavor_extra = f"{target}-{flavor}"
            metadata += f"Provides-Extra: {flavor_extra}\n"
            metadata += f'Requires-Dist: natpy-stdlib-{target}-{flavor}==1.2.0; extra == "{flavor_extra}"\n'
            metadata += f'Requires-Dist: natpy-stdlib[{flavor_extra}]==1.2.0; extra == "{flavor_extra}"\n'
    recipe_names = ["macos", "windows-gnu"]
    umbrella = _write_wheel_zip(
        dist / "natpy-stdlib",
        "natpy_stdlib-1.2.0-py3-none-any.whl",
        "natpy_stdlib-1.2.0.dist-info",
        _fake_recipe_members("1.2.0", recipe_names),
        metadata,
        _render_wheel_file("natpy 1.2.0", True, "py3-none-any"),
        None,
    )
    published = release / "published"
    published.mkdir()
    (published / "windows.txt").write_text("".join(f"{wheel_escape(p)}-1.2.0-py3-none-any.whl\n" for p in payloads[:2]))
    (published / "macos.txt").write_text("".join(f"{wheel_escape(p)}-1.2.0-py3-none-any.whl\n" for p in payloads[2:]))

    def gate(tag: str = "v1.2.0", lists: str = "published/*.txt") -> list[str]:
        return check_release(
            tag,
            [str(dist / "natpy_compiler-*-py3-none-*.whl")],
            [str(dist / "natpy-stdlib" / "natpy_stdlib-*.whl")],
            [str(release / lists)],
            recipe_names,
        )

    t.eq(gate(), [], "a complete release passes the gate")
    t.eq(gate("V1.2.0"), [], "the gate canonicalizes the tag")
    t.check(gate("v1.3.0") != [], "a tag that differs from the wheels is refused")
    t.check(gate("v1.2.0-3-gabc1234") != [], "a tag that is not a release is refused")
    t.check(gate("release-1") != [], "a tag that is not a version is refused")
    (published / "macos.txt").write_text(f"{wheel_escape(payloads[2])}-1.2.0-py3-none-any.whl\n")
    missing = gate()
    t.check(
        len(missing) == 1 and payloads[3] in missing[0].replace("_", "-"),
        f"a payload no leg published is reported: {missing}",
    )
    (published / "macos.txt").write_text("")
    (published / "windows.txt").write_text("")
    t.check(gate() != [], "nothing published is refused")
    for path in (win, mac, umbrella):
        t.check(path.is_file(), f"{path.name} exists")
    # The published lists are complete again for the checks below, which are about the compiler wheels.
    (published / "windows.txt").write_text("".join(f"{wheel_escape(p)}-1.2.0-py3-none-any.whl\n" for p in payloads[:2]))
    (published / "macos.txt").write_text("".join(f"{wheel_escape(p)}-1.2.0-py3-none-any.whl\n" for p in payloads[2:]))

    def gate_on(compiler_wheel: Path) -> list[str]:
        return check_release(
            "v1.2.0", [str(compiler_wheel)], [str(umbrella)], [str(published / "*.txt")], recipe_names
        )

    t.eq(gate_on(win), [], "one compiler wheel alone passes")
    other = build_compiler_wheel(stage_dir, dist / "other", "v1.3.0", "win_amd64", extras)
    t.check(any("1.3.0" in p for p in gate_on(other)), "a wheel of another version is reported")
    fewer = build_compiler_wheel(stage_dir, dist / "fewer", "v1.2.0", "win_amd64", ["macos-universal"])
    t.check(
        any("provides the extras" in p for p in gate_on(fewer)),
        "a compiler wheel whose extras differ from the umbrella's is reported",
    )
    no_flavors = build_compiler_wheel(stage_dir, dist / "no_flavors", "v1.2.0", "win_amd64", targets)
    t.check(
        any("provides the extras" in p for p in gate_on(no_flavors)),
        "a compiler wheel without the umbrella's flavor extras is reported",
    )
    unpinned = _write_wheel_zip(
        dist / "unpinned",
        "natpy_compiler-1.2.0-py3-none-win_amd64.whl",
        "natpy_compiler-1.2.0.dist-info",
        [],
        "Metadata-Version: 2.4\nName: natpy-compiler\nVersion: 1.2.0\n"
        + "".join(f'Provides-Extra: {extra}\nRequires-Dist: x; extra == "{extra}"\n' for extra in sorted(extras)),
        _render_wheel_file("natpy 1.2.0", False, "py3-none-win_amd64"),
        None,
    )
    t.check(any("does not require" in p for p in gate_on(unpinned)), "a compiler wheel without the stdlib pin")

    # The recipes the umbrella carries: the file for this release, and a marker that lists exactly the published ones.
    def gate_umbrella(name: str, members: list[_Member], names: Sequence[str] = recipe_names) -> list[str]:
        path = _write_wheel_zip(
            dist / name,
            "natpy_stdlib-1.2.0-py3-none-any.whl",
            "natpy_stdlib-1.2.0.dist-info",
            members,
            metadata,
            _render_wheel_file("natpy 1.2.0", True, "py3-none-any"),
            None,
        )
        return check_release("v1.2.0", [str(win)], [str(path)], [str(published / "*.txt")], names)

    def members(**options: object) -> list[_Member]:
        return _fake_recipe_members("1.2.0", recipe_names, **options)  # type: ignore[arg-type]

    t.eq(gate_umbrella("recipes_ok", members()), [], "the umbrella of the recipes the project publishes passes")
    t.check(
        any("no recipe file" in p for p in gate_umbrella("no_file", members(with_file=False))),
        "an umbrella without the recipe file is reported",
    )
    t.check(
        any("no marker" in p for p in gate_umbrella("no_marker", members(with_marker=False))),
        "an umbrella without the marker is reported",
    )
    t.check(
        any("the marker lists" in p for p in gate_umbrella("short_marker", members(marker_names=["macos"]))),
        "a marker that lists fewer recipes than the project publishes is reported",
    )
    t.check(
        any("the recipe file holds" in p for p in gate_umbrella("extra", _fake_recipe_members("1.2.0", [*recipe_names, "ps5"]))),
        "a recipe file with a recipe the project does not publish is reported",
    )
    t.check(
        any("natpy-version" in p for p in gate_umbrella("old_natpy", members(natpy_version="1.1.0"))),
        "a recipe file written by another natpy is reported",
    )
    t.check(
        any("cannot be read" in p for p in gate_umbrella("broken", members(text="[natpy-recipes\n"))),
        "a recipe file that is not TOML is reported",
    )
    # Console payloads, extras and recipes are refused even when every list agrees on them.
    t.eq(
        console_names(["natpy-stdlib-xbox-one-o0", "natpy_stdlib_ps5_os-1.2.0-py3-none-any.whl", "windows-gdk-x64",
                       "macos-universal", "windows-x86-64-gnu-o0", "web-wasm32", "ios-arm64-os-lto-shared"]),
        ["natpy-stdlib-xbox-one-o0", "natpy_stdlib_ps5_os-1.2.0-py3-none-any.whl", "windows-gdk-x64"],
        "the console names",
    )
    with_console = [*recipe_names, "xbox-one"]
    t.check(
        any("console recipes" in p for p in gate_umbrella(
            "console", _fake_recipe_members("1.2.0", with_console), with_console)),
        "a console recipe is refused even when the project publishes it",
    )
    console_wheel = build_compiler_wheel(stage_dir, dist / "console", "v1.2.0", "win_amd64", [*extras, "xbox-series"])
    t.check(any("console targets" in p for p in gate_on(console_wheel)), "a console extra is refused")
    (published / "console.txt").write_text("natpy_stdlib_xbox_one_o0-1.2.0-py3-none-any.whl\n")
    t.check(any("must not be distributed" in p for p in gate_on(win)), "a published console payload is refused")
    (published / "console.txt").unlink()
    t.check(
        gate_umbrella("other_names", members(), ["macos", "ps5"]) != [],
        "the gate compares with the recipes the project publishes",
    )


def _selftest_fetch(t: _Checks, scratch: Path) -> None:
    """The verified downloads of builder/fetch_support.py, over file URLs."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fetch_support

    scratch.mkdir(parents=True)
    source = scratch / "source.bin"
    source.write_bytes(b"pinned")
    digest = hashlib.sha256(b"pinned").hexdigest()
    target = scratch / "downloads" / "archive.bin"
    fetch_support.fetch_verified(source.as_uri(), target, digest)
    t.eq(target.read_bytes(), b"pinned", "a file with the pinned digest is kept")
    target.write_bytes(b"replaced")
    fetch_support.fetch_verified(source.as_uri(), target, digest)
    t.eq(target.read_bytes(), b"pinned", "a cached file with another digest is downloaded again")
    source.write_bytes(b"tampered")
    fetch_support.fetch_verified(source.as_uri(), target, digest)
    t.eq(target.read_bytes(), b"pinned", "a verified cached file needs no download")
    target.unlink()
    t.raises(
        fetch_support.ChecksumMismatch,
        lambda: fetch_support.fetch_verified(source.as_uri(), target, digest),
        "a download with another digest",
    )
    t.eq(list(target.parent.iterdir()), [], "a refused download leaves nothing behind")
    saved = os.environ.pop("NATPY_SELFTEST_SHA256", None)
    try:
        t.eq(fetch_support.pinned_sha256(digest, "NATPY_SELFTEST_SHA256"), digest, "the pinned digest is the default")
        os.environ["NATPY_SELFTEST_SHA256"] = "A" * 64
        t.eq(fetch_support.pinned_sha256(digest, "NATPY_SELFTEST_SHA256"), "a" * 64, "the variable names another digest")
        os.environ["NATPY_SELFTEST_SHA256"] = "none"
        t.raises(
            ValueError, lambda: fetch_support.pinned_sha256(digest, "NATPY_SELFTEST_SHA256"), "a value that is no digest"
        )
    finally:
        os.environ.pop("NATPY_SELFTEST_SHA256", None)
        if saved is not None:
            os.environ["NATPY_SELFTEST_SHA256"] = saved


# The scope tables of docs/04-compiler-internals/project-config.md section 4.
_S2_BASE_ONLY = {
    "lib-name",
    "version-source",
    "out-dir",
    "wheel-dir",
    "venv",
    "default-variant",
    "plain-dependencies",
    "recipes",
}
_S2_VARIANT_ONLY = {"inherits", "recipe", "ci-label", "publish", "wheel-group"}
# Section 4.9: the keys of a `[tool.natpy.recipes.<name>]` table (the last four are producer-local).
_S2_RECIPE = {
    "inherits",
    "publish",
    "target",
    "windows-toolchain",
    "cxx",
    "cc",
    "ar",
    "section-gc",
    "lto-cache",
    "include-dirs",
    "cflags",
    "cxxflags",
    "ccflags",
    "objcflags",
    "ldflags",
    "binary-ldflags",
    "defines",
    "env",
    "env-script",
    "vcvars",
    "export-ldflags",
    "export-ccflags",
    "export-defines",
    "export-include-dirs",
}
_S2_BOTH = {
    "docs",  # section 4.10: the umbrella's at the base level, a payload's in a variant
    "assets",
    "emit",
    "main",
    "source-paths",
    "inputs",
    "output",
    "libs",
    "target",
    "windows-toolchain",
    "cxx",
    "cc",
    "ar",
    "optimize",
    "lto",
    "debug",
    "embed-source",
    "no-stdlib",
    "refcount-opt",
    "line-directives",
    "pch",
    "sanitize",
    "backends",
    "stdlib-flavor",
    "lto-cache",
    "jobs",
    "include-dirs",
    "link-inputs",
    "runtime-files",
    "lib-search",
    "sources",
    "cflags",
    "cxxflags",
    "ccflags",
    "objcflags",
    "ldflags",
    "binary-ldflags",
    "extra-args",
    "export-ldflags",
    "linkage",
    "deploy",
    "bundle-id",
    "defines",
    "env",
    "env-script",
    "vcvars",
    "lib-flavor",
}
_S2_CI = {"default-label", "natpy-group", "index-url", "publish-url"}
_S2_STRING_LISTS = {
    "source-paths",
    "inputs",
    "libs",
    "include-dirs",
    "link-inputs",
    "runtime-files",
    "lib-search",
    "sources",
    "cflags",
    "cxxflags",
    "ccflags",
    "objcflags",
    "ldflags",
    "binary-ldflags",
    "extra-args",
    "export-ldflags",
    "export-ccflags",
    "export-include-dirs",
    "env-script",
    "sanitize",
    "backends",
    "plain-dependencies",
}
_S2_BOOLEANS = {
    "deploy",
    "lto",
    "debug",
    "embed-source",
    "no-stdlib",
    "refcount-opt",
    "line-directives",
    "pch",
    "section-gc",
    "publish",
}
_S2_STRINGS = {
    "emit",
    "main",
    "output",
    "target",
    "windows-toolchain",
    "cxx",
    "cc",
    "ar",
    "vcvars",
    "inherits",
    "recipe",
    "ci-label",
    "wheel-group",
    "lib-name",
    "version-source",
    "out-dir",
    "wheel-dir",
    "venv",
    "default-variant",
    "stdlib-flavor",
}


def _check_project_keys(pyproject: Path) -> list[str]:
    """Every key of `[tool.natpy]` is a known one, written in a scope that accepts it and with a value of its type."""
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    recipe = data["tool"]["natpy"]
    problems = []

    def check_table(label: str, table: Mapping, allowed: set[str]) -> None:
        for key, value in table.items():
            if key not in allowed:
                problems.append(f"{label}: unknown key or key of the wrong scope: {key!r}")
            elif key in _S2_STRING_LISTS and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
                problems.append(f"{label}: {key!r} must be a list of strings")
            elif key in _S2_BOOLEANS and not isinstance(value, bool):
                problems.append(f"{label}: {key!r} must be a boolean")
            elif key in _S2_STRINGS and not isinstance(value, str):
                problems.append(f"{label}: {key!r} must be a string")
            elif key == "optimize" and not (
                isinstance(value, int)
                and not isinstance(value, bool)
                and 0 <= value <= 3
                or value in ("0", "1", "2", "3", "s", "z")
            ):
                problems.append(f"{label}: 'optimize' must be 0 to 3, s or z")
            elif key in ("defines", "env", "export-defines") and not (
                isinstance(value, dict) and all(isinstance(v, (str, int, bool)) for v in value.values())
            ):
                problems.append(f"{label}: {key!r} must be a table of scalars")
            elif key == "lto-cache" and not (value is False or isinstance(value, str)):
                problems.append(f"{label}: 'lto-cache' must be a path or false")

    check_table(
        "[tool.natpy]",
        {k: v for k, v in recipe.items() if k not in ("variants", "recipes", "ci")},
        _S2_BASE_ONLY | _S2_BOTH,
    )
    check_table("[tool.natpy.ci]", recipe.get("ci", {}), _S2_CI)
    recipes = recipe.get("recipes", {})
    for name, declaration in recipes.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            problems.append(f"recipe name {name!r} is not [A-Za-z0-9_-]+")
        check_table(f"[tool.natpy.recipes.{name}]", declaration, _S2_RECIPE)
        parent = declaration.get("inherits")
        if parent is not None and ":" not in parent and parent not in recipes:
            problems.append(f"recipe {name!r} inherits the unknown recipe {parent!r}")
    for name, declaration in recipe.get("variants", {}).items():
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            problems.append(f"variant name {name!r} is not [A-Za-z0-9_-]+")
        check_table(f"[tool.natpy.variants.{name}]", declaration, _S2_VARIANT_ONLY | _S2_BOTH)
        parent = declaration.get("inherits")
        if parent is not None and parent not in recipe["variants"]:
            problems.append(f"variant {name!r} inherits the unknown variant {parent!r}")
        used = declaration.get("recipe")
        if used and ":" not in used and used not in recipes:
            problems.append(f"variant {name!r} names the unknown recipe {used!r}")
    return problems


def _selftest_stdlib_project(t: _Checks) -> None:
    pyproject = STDLIB_PROJECT_DIR / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    t.eq(data["project"]["name"], "natpy-stdlib", "stdlib distribution name")
    t.eq(data["project"]["dynamic"], ["version"], "the stdlib version is dynamic")
    recipe = data["tool"]["natpy"]
    for key, value in (
        ("emit", "library"),
        ("lib-name", "natpy_stdlib"),
        ("version-source", "compiler"),
        ("no-stdlib", True),
        ("source-paths", ["."]),
        ("inputs", ["."]),
        ("debug", False),
        ("sources", ["../../../third_party/miniz/miniz.c"]),
        ("include-dirs", ["../../../third_party/miniz"]),
        ("out-dir", "../../../build/natpy-stdlib"),
        ("wheel-dir", "../../../dist/natpy-stdlib"),
    ):
        t.eq(recipe.get(key), value, f"[tool.natpy] {key}")
    t.check((STDLIB_PROJECT_DIR / recipe["sources"][0]).is_file(), "the miniz source exists")
    t.check(
        (STDLIB_PROJECT_DIR / recipe["include-dirs"][0] / "miniz.h").is_file(), "the miniz include directory exists"
    )
    t.eq(_check_project_keys(pyproject), [], "every [tool.natpy] key is a known S2 key of the right scope and type")

    plan = read_stdlib_plan(pyproject)
    by_name = {v["name"]: v for v in plan["variants"]}
    flavors = ("o0", "o3-lto", "os", "os-lto")
    # The MSVC templates declare no LTO flavor: their `/GL` archives are huge and link only with the toolset that built
    # them. Nothing MSVC is published.
    msvc_prefixes = ("windows-msvc", "xbox-one-msvc", "xbox-series-msvc")
    msvc_flavors = ("o0", "os")

    def flavors_of(prefix_or_extra: str) -> tuple[str, ...]:
        return flavors

    # No shared twins: a page loads one module, and an Android library holds the stdlib.
    android_abis = ("arm64-v8a", "x86_64")
    static_only_prefixes = ("web", "android")
    static_only_extras = ("web-wasm32", "android-arm64-v8a", "android-x86-64")

    published = {
        f"{prefix}-{flavor}": (target, flavor, f"natpy-stdlib-{target}-{flavor}", prefix)
        for prefix, target in (
            ("windows-gnu", "windows-x86_64-gnu"),
            ("macos", "macos-universal"),
            ("ios-arm64", "ios-arm64"),
            ("ios-simulator-arm64", "ios-simulator-arm64"),
            ("web", "web-wasm32"),
            ("linux", "linux-x86_64"),
            *((f"android-{abi}", f"android-{abi}") for abi in android_abis),
        )
        for flavor in flavors_of(prefix)
    }
    # The dist name normalizes the target (`x86_64` -> `x86-64`).
    published = {
        name: (target, flavor, dist.replace("x86_64", "x86-64"), prefix)
        for name, (target, flavor, dist, prefix) in published.items()
    }
    for name, (target, flavor, dist, prefix) in published.items():
        variant = by_name.get(name, {})
        t.eq(
            (variant.get("target"), variant.get("flavor"), variant.get("dist"), variant.get("publish"), variant.get("recipe")),
            (target, flavor, dist, True, prefix),
            f"published stdlib variant {name} (built on the recipe of its platform)",
        )
    t.eq(
        sorted(variant["dist"] for variant in plan["variants"] if variant["publish"]),
        [f"natpy-stdlib-{flavor_extra}" for flavor_extra in plan["flavor_extras"]],
        "a payload distribution for each published flavor, named after its extra",
    )
    t.eq(
        plan["extras"],
        [
            "android-arm64-v8a",
            "android-x86-64",
            "ios-arm64",
            "ios-simulator-arm64",
            "linux-x86-64",
            "macos-universal",
            "web-wasm32",
            "windows-x86-64-gnu",
        ],
        "published stdlib extras",
    )
    t.eq(
        plan["flavor_extras"],
        sorted(
            [f"{extra}-{flavor}" for extra in plan["extras"] for flavor in flavors_of(extra)]
            + [
                f"{extra}-{flavor}-shared"
                for extra in plan["extras"]
                if extra not in static_only_extras
                for flavor in flavors_of(extra)
            ]
        ),
        "published stdlib flavor extras: one per target and flavor, static and (but for the browser and Android) shared",
    )
    unpublished = {v["name"] for v in plan["variants"] if not v["publish"]}
    t.eq(
        unpublished,
        {
            f"{base}-{flavor}"
            for base in (
                "linux-arm64", "ps4", "ps5", "windows-gdk-x64", "windows-gdk-x64-clang", "xbox-one", "xbox-series",
            )
            for flavor in flavors
        }
        | {
            f"{base}-{flavor}-shared"
            for base in (
                "linux-arm64", "windows-gdk-x64", "windows-gdk-x64-clang", "windows-clangcl",
                "xbox-one", "xbox-series",
            )
            for flavor in flavors
        }
        | {f"windows-clangcl-{flavor}" for flavor in flavors}
        | {f"{prefix}-{flavor}{linkage}" for prefix in msvc_prefixes for flavor in msvc_flavors for linkage in ("", "-shared")},
        "Linux arm64, the consoles, the MSVC templates and the Windows clang-cl desktop are not published",
    )

    # The target recipes (project-config.md sections 4.9 and 12): the umbrella wheel publishes one per platform, and the
    # consoles and the other templates stay private.
    recipes = recipe["recipes"]
    t.eq(
        plan["recipes"],
        [
            "android-arm64-v8a", "android-x86_64", "ios-arm64", "ios-simulator-arm64", "linux", "macos", "web",
            "windows-gnu",
        ],
        "the recipes the stdlib umbrella publishes",
    )
    t.eq(
        {name for name in recipes if not recipes[name].get("publish", True)},
        {
            "windows-clangcl", "xbox-common", "xbox-one", "xbox-series", "windows-msvc", "xbox-msvc-common", "xbox-one-msvc", "xbox-series-msvc",
            "linux-arm64", "ps4", "ps5", "windows-gdk-x64", "windows-gdk-x64-clang",
        },
        "the clang-cl base, the consoles, the MSVC recipes and the templates are private recipes",
    )
    t.eq(
        console_names([*plan["recipes"], *plan["extras"], *plan["flavor_extras"],
                       *(v["dist"] for v in plan["variants"] if v["publish"])]),
        [],
        "the stdlib project publishes nothing built against a console SDK",
    )
    for console in ("xbox-one", "xbox-series"):
        t.eq(recipes[console].get("inherits"), "xbox-common", f"{console} builds on the shared Xbox recipe")
        t.eq(recipes[f"{console}-msvc"].get("inherits"), "xbox-msvc-common", f"{console}-msvc builds on the MSVC Xbox base")
    t.eq(recipes["xbox-common"].get("inherits"), "windows-clangcl", "the shared Xbox recipe builds on clang-cl")
    t.eq(recipes["xbox-msvc-common"].get("inherits"), "windows-msvc", "the MSVC Xbox base builds on the MSVC recipe")
    t.eq(recipes["windows-clangcl"].get("windows-toolchain"), "clang-cl", "the clang-cl recipe selects clang-cl")
    t.check(
        all("vcvars" not in recipes[name] for name in ("windows-clangcl", "xbox-common", "xbox-one", "xbox-series")),
        "the clang-cl Xbox recipes need no Visual Studio environment",
    )
    t.eq(
        recipes["xbox-common"].get("binary-ldflags"),
        ["-Wl,/SUBSYSTEM:WINDOWS,/ENTRY:mainCRTStartup"],
        "a console program is a GUI-subsystem executable with the C runtime's entry point, which a library never takes",
    )
    t.eq(
        sorted(flag.split(":", 1)[1] for flag in recipes["xbox-common"]["export-ldflags"] if "/NODEFAULTLIB:" in flag),
        sorted(flag.split(":", 1)[1] for flag in recipes["xbox-msvc-common"]["export-ldflags"] if "/NODEFAULTLIB:" in flag),
        "the clang-cl Xbox recipe withholds the same default libraries as the MSVC template",
    )
    for name, declaration in recipes.items():
        unexpected = sorted(set(declaration) & {"optimize", "lto", "sanitize", "debug", "backends", "sources", "main"})
        t.eq(unexpected, [], f"recipe {name} carries no flavor and no sources")
    # A published recipe ships no files: directories start with a variable, programs come from PATH or a variable.
    for name in plan["recipes"]:
        link, chain = name, []
        while link:
            chain.append(recipes[link])
            link = recipes[link].get("inherits")
        for declaration in chain:
            for directory in declaration.get("include-dirs", []):
                t.check(directory.startswith("${"), f"published recipe {name}: include-dirs entry {directory!r} is a variable")
            for key in ("cxx", "cc", "ar"):
                program = declaration.get(key, "")
                t.check(
                    program.startswith("${") or not any(separator in program for separator in "/\\"),
                    f"published recipe {name}: {key} is a program looked up on PATH, or a variable",
                )
            t.check("${PROJECT_ROOT" not in json.dumps(declaration), f"published recipe {name} does not name the project root")
    pairs = [(v["target"], v["flavor"]) for v in plan["variants"] if v["publish"]]
    t.eq(len(pairs), len(set(pairs)), "(target, flavor) is unique among the published variants")
    # `scons stdlib_wheels` builds the variants of its own host triple and of its aliases, one platform of the release
    # workflow per triple below; a published variant of any other target would be an umbrella extra whose payload no
    # job builds.
    hosts = ("windows-x86_64-gnu", "macos-universal", "linux-x86_64")
    leg_targets = set().union(*(stdlib_leg_targets(host) for host in hosts))
    t.eq(
        {v["target"] for v in plan["variants"] if v["publish"]} - leg_targets,
        set(),
        "every published stdlib variant is built by a job of the release workflow",
    )
    listing = {"variants": plan["variants"]}
    t.eq(stdlib_variants_for_leg(listing, "windows-x86_64-msvc"), [], "no leg builds an MSVC payload")
    t.eq(stdlib_variants_for_leg(listing, "windows-x86_64-clangcl"), [], "no leg builds a clang-cl payload")
    t.eq(
        sorted(stdlib_variants_for_leg(listing, "windows-x86_64-gnu")),
        sorted(
            [f"windows-gnu-{flavor}{linkage}" for flavor in flavors for linkage in ("", "-shared")]
            + [f"web-{flavor}" for flavor in flavors]
        ),
        "the mingw leg builds its own payloads, static and shared, and the browser's",
    )
    t.eq(
        sorted(stdlib_variants_for_leg(listing, "macos-universal")),
        sorted(
            [f"{prefix}-{flavor}" for prefix in ("macos", "ios-arm64", "ios-simulator-arm64") for flavor in flavors]
            + [f"{prefix}-{flavor}-shared" for prefix in ("macos", "ios-arm64", "ios-simulator-arm64") for flavor in flavors]
        ),
        "the macOS leg builds the macOS and the iOS payloads, static and shared",
    )
    t.eq(
        sorted(stdlib_variants_for_leg(listing, "linux-x86_64")),
        sorted(
            [f"linux-{flavor}{linkage}" for flavor in flavors for linkage in ("", "-shared")]
            + [f"android-{abi}-{flavor}" for abi in android_abis for flavor in flavors]
        ),
        "the Linux leg builds its own payloads, static and shared, and Android's",
    )
    # Every target compiled with the NDK takes both programs from it, and links its C++ library into the image.
    for target in NDK_TARGETS:
        recipe_name = {v["recipe"] for v in plan["variants"] if v["target"] == target}.pop()
        t.eq(
            (recipes[recipe_name].get("cxx"), recipes[recipe_name].get("ar")),
            ("${NDK_BIN}/clang++", "${NDK_BIN}/llvm-ar"),
            f"the programs of {target}",
        )
        t.check("-static-libstdc++" in recipes[recipe_name]["ldflags"], f"{target} carries its C++ library")
    needs = "  NEEDED               {}\n"
    glibc = "    0x069691b4 0x00 03 GLIBC_{}\n"
    t.eq(
        manylinux_tag_of_listing(
            needs.format("libm.so.6") + needs.format("libc.so.6") + needs.format("ld-linux-x86-64.so.2")
            + "".join(glibc.format(version) for version in ("2.9", "2.38", "2.2.5", "2.34")), "natpy"),
        "manylinux_2_38_x86_64",
        "the platform tag of a Linux executable is the newest glibc it needs",
    )
    for listing_text in (needs.format("libstdc++.so.6") + glibc.format("2.34"), needs.format("libc.so.6")):
        try:
            manylinux_tag_of_listing(listing_text, "natpy")
        except ValueError:
            t.check(True, "refused")
        else:
            t.check(False, "a manylinux tag for an executable that loads libstdc++, or names no glibc")
    # Every iOS target the leg builds names its SDK variable in the pyproject, and the variable is the one xcrun fills.
    pyproject_text = pyproject.read_text(encoding="utf-8")
    for target in stdlib_leg_targets("macos-universal") - {"macos-universal"}:
        t.check(target in APPLE_SDK_VARIABLES, f"the iOS target {target} has an xcrun SDK mapping")
        variable, _sdk = APPLE_SDK_VARIABLES[target]
        t.check("${" + variable + ":-" in pyproject_text, f"the stdlib project reads {variable} for {target}")
    # Every target a leg compiles with Emscripten is one it builds, on the `web` recipe, which names the two programs
    # bare (PATH is where builder/emscripten_support.py puts them) and only for the backend that needs no threads.
    for target in EMSCRIPTEN_TARGETS:
        t.check(target in leg_targets, f"a leg builds the Emscripten target {target}")
        t.eq(
            sorted({v["recipe"] for v in plan["variants"] if v["target"] == target}),
            ["web"],
            f"the variants of {target} build on the web recipe",
        )
    t.eq((recipes["web"].get("cxx"), recipes["web"].get("ar")), ("em++", "emar"), "the web recipe's programs")
    for name in sorted(n for n in by_name if n.startswith("web")):
        chain, link = [], name
        while link:
            chain.append(recipe["variants"][link])
            link = recipe["variants"][link].get("inherits")
        t.eq(
            next((d["backends"] for d in chain if "backends" in d), None),
            ["no_gc"],
            f"{name} builds the no_gc backend only",
        )
        t.check(not name.endswith("-shared"), f"{name} is not a shared twin")
    t.eq(by_name["web-os-lto"]["ci_label"], "windows11", "ci-label of the browser variants is inherited")
    t.eq(by_name["ios-arm64-os-lto"]["flavor"], "os-lto", "optimize = \"s\" with lto is the os-lto flavor")
    t.eq(by_name["ios-simulator-arm64-os"]["ci_label"], "macos", "ci-label of the iOS variants")
    t.eq(by_name["macos-o3-lto"]["ci_label"], "macos", "ci-label is inherited")
    t.eq(by_name["xbox-series-os-lto-shared"]["ci_label"], "windows11", "ci-label is inherited through three parents")
    t.eq(
        sorted(name for name in by_name if name.startswith(msvc_prefixes) and "lto" in name),
        [],
        "no MSVC template is an LTO flavor",
    )
    t.check(all(v["emit"] == "library" for v in plan["variants"]), "every stdlib variant is a library")


# ---------------------------------------------------------------------------------------------------------------
# NatPy's own docs (wheel-distribution.md §7.1): the manual and the spec installed at lib/natpy/docs/natpy/
# ---------------------------------------------------------------------------------------------------------------

# The repository files the docs link to, shipped at their own relative place so every relative link still resolves.
NATPY_DOC_ROOT_FILES = ("README.md", "AGENTS.md", "LICENSE", "pyproject.toml.example", "builder/BUILDER.md")

_MD_LINK = re.compile(r"\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MD_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.S)


def natpy_doc_files(repo_root: Path) -> list[str]:
    """The `/`-separated repository paths of NatPy's shipped docs: `NATPY_DOC_ROOT_FILES` and every file in docs/."""
    files = list(NATPY_DOC_ROOT_FILES)
    docs = repo_root / "docs"
    files += sorted(path.relative_to(repo_root).as_posix() for path in docs.rglob("*") if path.is_file())
    return files


def broken_markdown_links(tree: Path) -> list[str]:
    """`<file>: <link>` for every relative link of a Markdown file in `tree` that names no file or directory there
    (links inside code are not links)."""
    problems: list[str] = []
    for md in sorted(tree.rglob("*.md")):
        text = _MD_CODE.sub("", md.read_text(encoding="utf-8"))
        for match in _MD_LINK.finditer(text):
            link = match.group(1).split("#", 1)[0]
            if not link or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", link) or link.startswith("/"):
                continue
            target = Path(os.path.normpath(md.parent / link))
            inside = os.path.commonpath([str(tree.resolve()), str(target.resolve())]) == str(tree.resolve())
            if not inside or not target.exists():
                problems.append(f"{md.relative_to(tree).as_posix()}: {match.group(1)}")
    return problems


def stage_natpy_docs(repo_root: Path, dest: Path) -> list[str]:
    """Copies NatPy's docs into `dest` (a staged `lib/natpy/docs/natpy/`) and returns the files copied; raises
    ValueError naming every relative link that leaves the staged tree, so the shipped docs stay self-contained."""
    files = natpy_doc_files(repo_root)
    for relative in files:
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo_root / relative, target)
    problems = broken_markdown_links(dest)
    if problems:
        raise ValueError("relative links of the shipped docs that leave them:\n  " + "\n  ".join(problems))
    return files


def _selftest_natpy_docs(t: _Checks, scratch: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    dest = scratch / "lib" / "natpy" / "docs" / "natpy"
    files = stage_natpy_docs(repo_root, dest)
    for expected in ("README.md", "docs/user-manual.md", "docs/04-compiler-internals/wheel-distribution.md"):
        t.check(expected in files and (dest / expected).is_file(), f"natpy docs: {expected} is staged")
    broken = scratch / "broken"
    (broken / "a").mkdir(parents=True)
    (broken / "a" / "x.md").write_text("[ok](y.md) [out](../../z.md) [gone](q.md) `[code](no.md)` [web](https://x)\n")
    (broken / "a" / "y.md").write_text("")
    t.eq(broken_markdown_links(broken), ["a/x.md: ../../z.md", "a/x.md: q.md"], "natpy docs: broken links are found")


def run_selftest() -> int:
    """Runs every group of checks (an exception in one is a failure, not an abort); returns 1 on a failure."""
    checks = _Checks()
    with tempfile.TemporaryDirectory(prefix="natpy-wheel-support-") as directory:
        scratch = Path(directory)
        groups: list[tuple[str, Callable[[], object]]] = [
            ("versions", lambda: _selftest_versions(checks)),
            ("mach-o platform tags", lambda: _selftest_macho(checks, scratch / "macho")),
            ("objdump imports", lambda: _selftest_objdump(checks)),
            ("stdlib project", lambda: _selftest_stdlib_project(checks)),
            ("compiler wheel", lambda: _selftest_compiler_wheel(checks, scratch / "wheel")),
            ("release gate", lambda: _selftest_release_gate(checks, scratch / "gate")),
            ("natpy docs", lambda: _selftest_natpy_docs(checks, scratch / "docs")),
            ("verified downloads", lambda: _selftest_fetch(checks, scratch / "fetch")),
        ]
        for label, group in groups:
            try:
                group()
            except Exception as error:  # noqa: BLE001
                checks.check(False, f"{label}: raised {type(error).__name__}: {error}")
    for failure in checks.failures:
        print(f"wheel_support: FAIL: {failure}", file=sys.stderr)
    print(f"wheel_support: self-test: {checks.count - len(checks.failures)}/{checks.count} checks passed")
    return 1 if checks.failures else 0


# ---------------------------------------------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wheel_support.py", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("selftest", help="run the self-test (the default)")

    version = commands.add_parser("version", help="print the PEP 440 version of a git describe string")
    version.add_argument("describe")

    release = commands.add_parser("check-release", help="check the wheels of a release before they are published")
    release.add_argument("tag", help="the git tag of the release, e.g. v1.2.0")
    release.add_argument("--compiler", action="append", default=[], metavar="GLOB", help="compiler wheels (repeatable)")
    release.add_argument(
        "--umbrella", action="append", default=[], metavar="GLOB", help="the natpy-stdlib umbrella wheel"
    )
    release.add_argument(
        "--published",
        action="append",
        default=[],
        metavar="GLOB",
        help="files listing the stdlib payload wheels each leg published (repeatable)",
    )

    plan = commands.add_parser("stdlib-plan", help="print the stdlib project's variants, read from its pyproject.toml")
    plan.add_argument(
        "--natpy", metavar="EXE", help="also run `EXE --list-variants` and compare; exit 1 on a difference"
    )

    args = parser.parse_args(argv)
    if args.command in (None, "selftest"):
        return run_selftest()
    if args.command == "version":
        try:
            print(version_from_git_describe(args.describe))
        except ValueError as error:
            print(f"wheel_support: {error}", file=sys.stderr)
            return 1
        return 0
    if args.command == "check-release":
        problems = check_release(args.tag, args.compiler, args.umbrella, args.published)
        for problem in problems:
            print(f"wheel_support: release check: {problem}", file=sys.stderr)
        if not problems:
            print(f"wheel_support: the wheels of {args.tag} agree on version {version_from_git_describe(args.tag)}")
        return 1 if problems else 0
    if args.command == "stdlib-plan":
        expected = read_stdlib_plan()
        print(json.dumps(expected, indent=2))
        if args.natpy:
            differences = compare_stdlib_plan(expected, natpy_list_variants(args.natpy))
            for difference in differences:
                print(f"wheel_support: --list-variants differs: {difference}", file=sys.stderr)
            return 1 if differences else 0
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
