#!/usr/bin/env python3
"""Use locally built NatPy wheels in a project without publishing them.

A change to the compiler or the stdlib reaches a project only through the registry: a pull request, a tag and a
release build, an hour or more. This builds the same wheels on this machine and installs them into a project's virtual
environment, over whatever `uv sync` put there. The same tool installs any NatPy library's locally built wheels (the
payload and umbrella wheels `natpy --emit wheel` / `--emit umbrella-wheel` write), so a library change can be tried
in a program that depends on it the same way (docs/04-compiler-internals/local-wheels.md).

    python tools/local_wheels.py build                         # this checkout: compiler + stdlib wheels, into dist/
    python tools/local_wheels.py install ~/repos/mygame        # install them into mygame's environment
    python tools/local_wheels.py install ~/repos/mygame --wheels ~/repos/mylib/dist     # a library's wheels as well
    python tools/local_wheels.py status ~/repos/mygame         # what the environment holds

Then run the project's commands without letting uv sync the environment back: `uv run --no-sync ...` or
`UV_NO_SYNC=1`. `uv sync --locked` restores the registry's versions. Only the Python standard library and `uv` are used.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STDLIB_PREFIX = "natpy_stdlib_"


def environment_of(project: Path, environ: dict[str, str] | None = None) -> Path:
    """The virtual environment `uv` uses for `project`: UV_PROJECT_ENVIRONMENT if set (a relative one is relative to
    the project), else `<project>/.venv`. A path with a `pyvenv.cfg` is taken as the environment itself."""
    environ = os.environ if environ is None else environ
    if (project / "pyvenv.cfg").is_file():
        return project

    configured = environ.get("UV_PROJECT_ENVIRONMENT")
    if configured:
        path = Path(configured)
        return path if path.is_absolute() else project / path

    return project / ".venv"


def wheels_in(directories: list[Path], targets: list[str] | None = None) -> list[Path]:
    """The wheels directly in `directories`, in a stable order. With `targets`, a stdlib payload wheel
    (`natpy_stdlib_<target>[_<group>]`, target spelled with `_`) is kept only for those targets; every other wheel is
    kept."""
    names = [STDLIB_PREFIX + target.replace("-", "_") for target in targets or []]
    prefixes = tuple(name + end for name in names for end in ("-", "_"))
    wheels = list[Path]()
    for directory in directories:
        for wheel in sorted(directory.glob("*.whl")):
            if prefixes and wheel.name.startswith(STDLIB_PREFIX) and not wheel.name.startswith(prefixes):
                continue

            wheels.append(wheel)

    return wheels


def install_command(environment: Path, wheels: list[Path]) -> list[str]:
    """`--no-deps`: just these files (the dependency closure comes from `uv sync`), `--reinstall` so a wheel of the
    version already installed is replaced, `--no-index` so the registry's wheel of that version can never win."""
    return [
        "uv",
        "pip",
        "install",
        "--python",
        str(environment),
        "--no-deps",
        "--reinstall",
        "--no-index",
        *[str(wheel) for wheel in wheels],
    ]


def compiler_binary(mode: str) -> Path:
    candidates = sorted((ROOT / "build" / "scons").glob(f"{mode}-*/bin/natpy*"))
    candidates = [c for c in candidates if c.suffix in ("", ".exe") and c.is_file()]
    if not candidates:
        raise FileNotFoundError(f"no {mode} natpy under {ROOT / 'build' / 'scons'}")

    return candidates[0]


def wheel_identity(wheel: Path) -> tuple[str, str]:
    """(normalized distribution name, version) from a wheel's file name."""
    name, version = wheel.name.split("-")[:2]
    return name.lower().replace("_", "-"), version


def stale_packages(installed: dict[str, str], wheels: list[Path]) -> list[str]:
    """Installed packages that belong to the family of a wheel being installed but are at another version: a payload
    (`natpy-stdlib-macos-universal-o3-lto`) of a distribution (`natpy-stdlib`) whose own wheel is replaced, that was not
    rebuilt. NatPy refuses an environment holding one library at two versions, so they are removed. The
    family is the longest installed-wheel name that is a prefix of the package (`natpy-stdlib-...` is not `natpy`'s)."""
    versions = dict(wheel_identity(w) for w in wheels)
    stale = list[str]()
    for package, version in sorted(installed.items()):
        if package in versions:
            continue

        family = [n for n in versions if package.startswith(n + "-")]
        if family and version != versions[max(family, key=len)]:
            stale.append(package)

    return stale


def one_per_payload(variants: list[str], listing: dict) -> list[str]:
    """`variants` without those whose payload an earlier one already builds (`wheel-group`). An unknown name stays, for
    natpy to report."""
    dists = {variant["name"]: variant["dist"] for variant in listing["variants"]}
    first = dict[str, str]()
    for name in variants:
        first.setdefault(dists.get(name, name), name)

    return list(first.values())


def build(args: argparse.Namespace) -> int:
    """Everything through SCons, or, with --stdlib-variant, just the compiler wheel and the payloads of the named stdlib variants
    (the whole stdlib matrix is every flavor of every target this host builds, many minutes)."""
    jobs = ["-j", str(os.cpu_count() or 4)]
    if not args.stdlib_variant:
        command = ["scons", *jobs, "package", "wheel=1", "stdlib_wheels", "stdlib_umbrella_wheel", f"mode={args.mode}"]
        print("+", " ".join(command), file=sys.stderr)
        return subprocess.call(command, cwd=ROOT)

    command = ["scons", *jobs, "package", "wheel=1", f"mode={args.mode}"]
    print("+", " ".join(command), file=sys.stderr)
    code = subprocess.call(command, cwd=ROOT)
    if code != 0:
        return code

    natpy = str(compiler_binary(args.mode))
    stdlib = str(ROOT / "runtime" / "python" / "natpy_stdlib")
    out = str(ROOT / "dist" / "natpy-stdlib")
    listing = subprocess.run([natpy, "--project", stdlib, "--list-variants"], stdout=subprocess.PIPE, encoding="utf-8")
    if listing.returncode != 0:
        return listing.returncode

    variants = one_per_payload(args.stdlib_variant, json.loads(listing.stdout))
    steps = [[natpy, "--project", stdlib, "--variant", v, "--emit", "wheel", "-o", out] for v in variants]
    steps.append([natpy, "--project", stdlib, "--emit", "umbrella-wheel", "-o", out])
    for step in steps:
        print("+", " ".join(step), file=sys.stderr)
        code = subprocess.call(step, cwd=ROOT)
        if code != 0:
            return code

    return 0


def install(args: argparse.Namespace) -> int:
    project = Path(args.project).expanduser().resolve()
    environment = environment_of(project)
    if not (environment / "pyvenv.cfg").is_file():
        print(f"error: {environment} is not a virtual environment; run `uv sync` in {project} first", file=sys.stderr)
        return 1

    directories = [Path(d).expanduser().resolve() for d in args.wheels] or [ROOT / "dist", ROOT / "dist" / "natpy-stdlib"]
    wheels = wheels_in(directories, args.target)
    if not wheels:
        print(f"error: no wheels in {', '.join(map(str, directories))}; run `build` first", file=sys.stderr)
        return 1

    command = install_command(environment, wheels)
    print("+ uv pip install ... (%d wheels) into %s" % (len(wheels), environment), file=sys.stderr)
    code = subprocess.call(command, cwd=project)
    if code == 0:
        listing = subprocess.run(
            ["uv", "pip", "list", "--python", str(environment), "--format", "freeze"], capture_output=True, text=True
        )
        installed = dict(
            (line.split("==")[0].lower().replace("_", "-"), line.split("==")[1])
            for line in listing.stdout.splitlines()
            if "==" in line
        )
        stale = stale_packages(installed, wheels)
        if stale:
            print("+ uv pip uninstall (other versions of the same families): " + ", ".join(stale), file=sys.stderr)
            code = subprocess.call(["uv", "pip", "uninstall", "--python", str(environment), *stale], cwd=project)

    if code == 0:
        print("installed; run the project's commands with `uv run --no-sync` (or UV_NO_SYNC=1): a plain `uv run` or "
              "`uv sync` would put the registry's versions back", file=sys.stderr)

    return code


def status(args: argparse.Namespace) -> int:
    environment = environment_of(Path(args.project).expanduser().resolve())
    listing = subprocess.run(
        ["uv", "pip", "list", "--python", str(environment), "--format", "freeze"], capture_output=True, text=True
    )
    if listing.returncode != 0:
        sys.stderr.write(listing.stderr)
        return listing.returncode

    for line in listing.stdout.splitlines():
        name = line.split("==")[0].lower().replace("_", "-")
        if name.startswith("natpy") or name in args.also:
            print(line)

    return 0


def self_test() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        base = Path(scratch)
        (base / "p").mkdir()
        assert environment_of(base / "p", {}) == base / "p" / ".venv"
        assert environment_of(base / "p", {"UV_PROJECT_ENVIRONMENT": "/v/e"}) == Path("/v/e")
        assert environment_of(base / "p", {"UV_PROJECT_ENVIRONMENT": "e"}) == base / "p" / "e"
        (base / "p" / "pyvenv.cfg").write_text("")
        assert environment_of(base / "p", {"UV_PROJECT_ENVIRONMENT": "/v/e"}) == base / "p"
        for name in (
            "natpy_compiler-1.0-py3-none-any.whl",
            "natpy_stdlib-1.0-py3-none-any.whl",
            "natpy_stdlib_macos_universal-1.0-py3-none-any.whl",
            "natpy_stdlib_macos_universal_lto-1.0-py3-none-any.whl",
            "natpy_stdlib_ios_arm64-1.0-py3-none-any.whl",
            "readme.txt",
        ):
            (base / name).write_text("")
        names = [w.name for w in wheels_in([base])]
        assert len(names) == 5 and "readme.txt" not in names
        only_macos = [w.name for w in wheels_in([base], ["macos-universal"])]
        assert only_macos == [
            "natpy_compiler-1.0-py3-none-any.whl",
            "natpy_stdlib-1.0-py3-none-any.whl",
            "natpy_stdlib_macos_universal-1.0-py3-none-any.whl",
            "natpy_stdlib_macos_universal_lto-1.0-py3-none-any.whl",
        ], only_macos
        installed = {
            "natpy-compiler": "1.0",
            "natpy-stdlib": "1.0",
            "natpy-stdlib-macos-universal": "1.0",
            "natpy-stdlib-macos-universal-lto": "0.9",
            "natpy-stdlib-macos-universal-shared": "1.0",
            "other": "3",
        }
        wheels = [Path("natpy_compiler-1.0-py3-none-any.whl"), Path("natpy_stdlib-1.0-py3-none-any.whl"),
                  Path("natpy_stdlib_macos_universal-1.0-py3-none-any.whl")]
        assert stale_packages(installed, wheels) == ["natpy-stdlib-macos-universal-lto"]
        command = install_command(Path("/v"), [Path("/w/a.whl")])
        assert command[-1] == "/w/a.whl" and "--no-deps" in command and "--no-index" in command
        plan = {"variants": [{"name": "a", "dist": "x"}, {"name": "b", "dist": "x"}, {"name": "c", "dist": "y"}]}
        assert one_per_payload(["b", "a", "c", "typo"], plan) == ["b", "c", "typo"]
    print("local_wheels self-test passed")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--self-test", action="store_true", help="check the helpers and exit")
    sub = parser.add_subparsers(dest="command")
    p_build = sub.add_parser("build", help="build this checkout's compiler and stdlib wheels into dist/")
    p_build.add_argument("--mode", default="retail", choices=["local_debug", "testing", "retail"],
                         help="how the compiler is built (default retail: a project's builds run it a lot)")
    p_build.add_argument("--stdlib-variant", action="append", default=[], metavar="VARIANT",
                         help="build only the payload of this stdlib variant (macos-os-lto; `natpy --project runtime/python/natpy_stdlib "
                              "--list-variants` names them; repeatable) instead of the whole matrix")
    p_install = sub.add_parser("install", help="install locally built wheels into a project's environment")
    p_install.add_argument("project", help="the project directory (or its virtual environment)")
    p_install.add_argument("--wheels", action="append", default=[], metavar="DIR",
                           help="a directory of wheels to install (repeatable; default: this checkout's dist/ and "
                                "dist/natpy-stdlib/); add a library's dist/ to try a library change as well")
    p_install.add_argument("--target", action="append", default=None, metavar="TARGET",
                           help="install only the stdlib payloads of this target (e.g. macos-universal; repeatable)")
    p_status = sub.add_parser("status", help="list the NatPy packages installed in a project's environment")
    p_status.add_argument("project")
    p_status.add_argument("--also", action="append", default=[], metavar="NAME", help="list this package as well")
    args = parser.parse_args()
    if args.self_test:
        return self_test()

    handlers = {"build": build, "install": install, "status": status}
    if args.command not in handlers:
        parser.print_help()
        return 2

    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
