#!/usr/bin/env python3
"""The package index NatPy's own wheels are installed from: static pages in the format of PyPI's simple index
(https://packaging.python.org/en/latest/specifications/simple-repository-api/), whose links are the wheels attached to
the GitHub releases. Nothing is kept between runs: the pages are always written from every published release.

    python tools/package_index.py metadata release                           writes <wheel>.metadata beside each wheel
    python tools/package_index.py site --repository owner/name --out site    writes site/simple/ (needs `gh`)
    python tools/package_index.py self-test

An installer resolves versions from the `<wheel>.metadata` files, which spares it the wheels it does not install.
See docs/04-compiler-internals/wheel-distribution.md section 9.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from email.parser import BytesHeaderParser
from pathlib import Path


@dataclass(frozen=True)
class IndexedWheel:
    filename: str
    url: str
    sha256: str
    metadata: bytes          # the wheel's METADATA, served at `<url>.metadata`

    @property
    def project(self) -> str:
        return re.sub(r"[-_.]+", "-", self.filename.split("-")[0]).lower()


def wheel_metadata(wheel: Path) -> bytes:
    """The METADATA file inside `wheel`."""
    with zipfile.ZipFile(wheel) as archive:
        names = [name for name in archive.namelist() if re.fullmatch(r"[^/]+\.dist-info/METADATA", name)]
        if len(names) != 1:
            raise ValueError(f"{wheel.name}: expected one METADATA, found {names}")
        return archive.read(names[0])


def write_metadata(directory: Path) -> list[Path]:
    """Writes `<wheel>.metadata` beside every wheel below `directory`."""
    written = []
    for wheel in sorted(directory.rglob("*.whl")):
        path = wheel.with_name(wheel.name + ".metadata")
        path.write_bytes(wheel_metadata(wheel))
        written.append(path)
    return written


def local_wheels(directory: Path, base_url: str) -> list[IndexedWheel]:
    """The wheels in `directory`, served at `base_url`."""
    return [
        IndexedWheel(wheel.name, base_url + wheel.name, hashlib.sha256(wheel.read_bytes()).hexdigest(),
                     wheel_metadata(wheel))
        for wheel in sorted(directory.glob("*.whl"))
    ]


def _gh(*arguments: str) -> str:
    return subprocess.run(["gh", *arguments], check=True, stdout=subprocess.PIPE, encoding="utf-8").stdout


def release_wheels(repository: str) -> list[IndexedWheel]:
    """The wheels of every published release of `repository`. The digests are the ones GitHub computed on upload."""
    wheels = []
    releases = _gh("api", "--paginate", f"repos/{repository}/releases?per_page=100",
                   "--jq", ".[] | select(.draft | not) | [.id, .tag_name] | @json")
    for release_id, tag in map(json.loads, releases.splitlines()):
        listing = _gh("api", "--paginate", f"repos/{repository}/releases/{release_id}/assets?per_page=100",
                      "--jq", ".[] | [.name, .browser_download_url, .digest] | @json")
        assets = {name: (url, digest) for name, url, digest in map(json.loads, listing.splitlines())}
        names = sorted(name for name in assets if name.endswith(".whl"))
        if not names:
            continue
        with tempfile.TemporaryDirectory() as scratch:
            _gh("release", "download", tag, "-R", repository, "--pattern", "*.whl.metadata", "--dir", scratch)
            for name in names:
                metadata = (Path(scratch) / f"{name}.metadata").read_bytes()
                for asset, content in ((name, None), (f"{name}.metadata", metadata)):
                    digest = assets[asset][1] or ""
                    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                        raise ValueError(f"{tag}: {asset} has no SHA-256 digest")
                    if content is not None and digest != f"sha256:{hashlib.sha256(content).hexdigest()}":
                        raise ValueError(f"{tag}: {asset} was downloaded with other contents")
                url, digest = assets[name]
                wheels.append(IndexedWheel(name, url, digest.removeprefix("sha256:"), metadata))
    return wheels


def _page(title: str, body: Iterable[str]) -> str:
    return "\n".join([
        "<!DOCTYPE html>", "<html lang=\"en\">", "<head>", "<meta charset=\"utf-8\">",
        "<meta name=\"pypi:repository-version\" content=\"1.0\">", f"<title>{html.escape(title)}</title>", "</head>",
        "<body>", f"<h1>{html.escape(title)}</h1>", *body, "</body>", "</html>", "",
    ])


def write_index(wheels: Iterable[IndexedWheel], out: Path) -> list[str]:
    """Writes the pages below `out` (`index.html` and `<project>/index.html`); returns the projects."""
    projects: dict[str, dict[str, IndexedWheel]] = {}
    for wheel in wheels:
        files = projects.setdefault(wheel.project, {})
        if wheel.filename in files:
            raise ValueError(f"two releases hold {wheel.filename}")
        files[wheel.filename] = wheel
    if not projects:
        raise ValueError("no wheel to index")
    out.mkdir(parents=True, exist_ok=True)
    links = [f'<a href="{name}/">{name}</a><br>' for name in sorted(projects)]
    (out / "index.html").write_text(_page("NatPy packages", links), encoding="utf-8")
    for name, files in projects.items():
        links = []
        for filename, wheel in sorted(files.items()):
            digest = f"sha256={hashlib.sha256(wheel.metadata).hexdigest()}"
            attributes = f' data-core-metadata="{digest}" data-dist-info-metadata="{digest}"'
            if python := BytesHeaderParser().parsebytes(wheel.metadata)["Requires-Python"]:
                attributes += f' data-requires-python="{html.escape(python)}"'
            links.append(f'<a href="{html.escape(wheel.url)}#sha256={wheel.sha256}"{attributes}>{filename}</a><br>')
        (out / name).mkdir(exist_ok=True)
        (out / name / "index.html").write_text(_page(name, links), encoding="utf-8")
    return sorted(projects)


def write_site(repository: str, out: Path) -> list[str]:
    projects = write_index(release_wheels(repository), out / "simple")
    link = f"https://github.com/{repository}"
    (out / "index.html").write_text(
        _page("NatPy package index", [f'<p>The <a href="simple/">packages</a> of <a href="{link}">NatPy</a>.</p>']),
        encoding="utf-8",
    )
    return projects


def self_test() -> None:
    def check(condition: bool, what: str) -> None:
        if not condition:
            raise SystemExit(f"FAIL: {what}")

    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        names = ("natpy_stdlib_ios_arm64_o0-1.2.0rc1-py3-none-any.whl", "natpy_stdlib_ios_arm64_o0-1.2.0-py3-none-any.whl",
                 "natpy_compiler-1.2.0-py3-none-win_amd64.whl")
        for name in names:
            with zipfile.ZipFile(work / name, "w") as archive:
                extra = "Requires-Python: >=3.12\n" if "compiler" in name else ""
                archive.writestr(f"{'-'.join(name.split('-')[:2])}.dist-info/METADATA", f"Name: x\n{extra}\nbody\n")
        written = write_metadata(work)
        check([path.name for path in written] == sorted(f"{name}.metadata" for name in names), "a metadata file a wheel")
        check(written[0].read_bytes() == b"Name: x\nRequires-Python: >=3.12\n\nbody\n", "the metadata is the wheel's own")

        wheels = local_wheels(work, "https://example.org/v1/")
        check(write_index(wheels, work / "simple") == ["natpy-compiler", "natpy-stdlib-ios-arm64-o0"], "the projects")
        page = (work / "simple/natpy-stdlib-ios-arm64-o0/index.html").read_text(encoding="utf-8")
        digest = hashlib.sha256((work / names[0]).read_bytes()).hexdigest()
        check(page.count("<a ") == 2, "one link for each version")
        check(f'href="https://example.org/v1/{names[0]}#sha256={digest}"' in page, "a link carries the wheel's digest")
        metadata_digest = hashlib.sha256(b"Name: x\n\nbody\n").hexdigest()
        check(f'data-core-metadata="sha256={metadata_digest}"' in page, "a link announces the metadata file")
        check("requires-python" not in page, "no Requires-Python where the wheel has none")
        page = (work / "simple/natpy-compiler/index.html").read_text(encoding="utf-8")
        check('data-requires-python="&gt;=3.12"' in page, "Requires-Python is escaped")
        for bad, what in ((wheels + wheels[:1], "a file name used twice"), ([], "an empty index")):
            try:
                write_index(bad, work / "bad")
            except ValueError:
                continue
            check(False, f"{what} is refused")
    print("PASS: package index")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    metadata = commands.add_parser("metadata", help="write <wheel>.metadata beside every wheel of a directory")
    metadata.add_argument("directory", type=Path)
    site = commands.add_parser("site", help="write the site from the published releases")
    site.add_argument("--repository", required=True, metavar="OWNER/NAME")
    site.add_argument("--out", required=True, type=Path)
    commands.add_parser("self-test")
    args = parser.parse_args()
    if args.command == "metadata":
        if not write_metadata(args.directory):
            raise SystemExit(f"error: no wheel in {args.directory}")
    elif args.command == "site":
        print("\n".join(write_site(args.repository, args.out)))
    else:
        self_test()
    return 0


if __name__ == "__main__":
    sys.exit(main())
