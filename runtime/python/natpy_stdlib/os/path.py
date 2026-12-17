"""os.path -- POSIX pathname manipulation.

A real nested stdlib module (`NatPy::os::path`). Reach it as CPython
does: `import os` + `os.path.join(...)`, `import os.path`, `from os import
path`, or `from os.path import join` (modules.md §2a).

This folds together the POSIX-relevant parts of CPython 3.14.6's
`posixpath.py` + `genericpath.py`. Deviations, all deliberate:

* **One path model, `/`-separated.** No `bytes` paths; the separator (`sep`) is `/` on every platform and
  every result uses it. On POSIX that is `posixpath`. **On Windows** the same functions also understand what
  `ntpath` does -- a drive (`C:`), a UNC share (`//host/share`), backslashes in the input (read as `/`) -- and
  return `/`-separated text, which every Windows API accepts: `join("C:/a", "b")` is `"C:/a/b"`, `dirname("C:/a")`
  is `"C:/"`, `splitdrive("C:/a")` is `("C:", "/a")`, `isabs` follows CPython 3.13+ (`C:/x` and `//host/share`
  are absolute, `/x` alone is not), `normcase` lower-cases, `abspath` of `/x` keeps the current drive. The
  platform check is compile-time, so POSIX builds contain none of it in effect. `os.getcwd()` and the other `os`
  calls that hand back system paths still return the system's own spelling (backslashes on Windows): pass them
  through `os.path` / `pathlib.Path` to get the `/` form.
* `commonprefix` and `commonpath` take `list[str]`, not `list[PathLike]`:
  NatPy's `list[T]` is invariant, so a `list[PathLike]` parameter would
  reject an ordinary `list[str]` literal at the call site -- unlike a
  single-`PathLike` parameter, which any `str` argument upcasts to
  individually. Every other function takes `os.PathLike` (which `str` and
  `os.DirEntry` satisfy) and normalizes through `os.fspath`.
* `expanduser` expands a leading `~` from the environment only (`HOME` on POSIX, `USERPROFILE` or
  `HOMEDRIVE` + `HOMEPATH` on Windows); the password database is not consulted, so `~user` is returned
  unchanged.
* **Not implemented** (each needs a subsystem NatPy's `os` lacks):
  `realpath` (symlink-loop resolution), `ismount`, `expandvars` (`re`), `sameopenfile` (`os.fstat`), `relpath`'s `bytes`
  branch, `supports_unicode_filenames`, `ALLOW_MISSING`.
"""
from __future__ import annotations

from builtins import _PathLike as PathLike

import os
from natpy import __emit_cpp__, __noexcept__
from stat import S_ISDIR, S_ISLNK, S_ISREG

# Path-related constants (POSIX values, except `pathsep` / `devnull` below). `os` re-exports the same names.
sep: str = "/"
altsep: str | None = None
extsep: str = "."
curdir: str = "."
pardir: str = ".."
defpath: str = "/bin:/usr/bin"


# --- pure string operations ------------------------------------------- #

def normcase(s: PathLike) -> str:
    """Normalize case of a pathname -- a no-op on POSIX, lower case with `/` separators on Windows; still runs
    `fspath` so a `PathLike` argument is accepted."""
    text: str = _p(s)
    if _WINDOWS:
        return text.lower()
    return text


def isabs(s: PathLike) -> bool:
    """True if *s* begins with a `/`. On Windows (CPython 3.13+'s rule): a drive and a root (`C:/x`) or a
    UNC path (`//host/share`); `/x` alone is not absolute."""
    p: str = _p(s)
    if _WINDOWS:
        head: str = p[:3]
        return head[:2] == "//" or (len(head) == 3 and head[1:2] == ":" and head[2:3] == "/" and _is_drive_letter(head[0:1]))
    return p.startswith(sep)


def join(a: PathLike, *p: PathLike) -> str:
    """Join path components with `/`. An absolute component discards
    everything before it; an empty trailing component leaves a trailing
    separator. On Windows drives and roots follow `ntpath.join` (separators come out as `/`)."""
    path: str = _p(a)
    if _WINDOWS:
        others: list[str] = []
        for b in p:
            others.append(_p(b))
        return _nt_join(path, others)
    for b in p:
        bs: str = os.fspath(b)
        if bs.startswith(sep) or path == "":
            path = bs
        elif path.endswith(sep):
            path = path + bs
        else:
            path = path + sep + bs
    return path


def split(p: PathLike) -> tuple[str, str]:
    """Split *p* into `(head, tail)` where *tail* is everything after the
    final `/`. Trailing slashes are stripped from *head* unless it is all
    slashes (the root)."""
    s: str = _p(p)
    if _WINDOWS:
        return _nt_split(s)
    i: int = s.rfind(sep) + 1
    head: str = s[:i]
    tail: str = s[i:]
    if head != "" and head.strip(sep) != "":
        head = head.rstrip(sep)
    return (head, tail)


def splitext(p: PathLike) -> tuple[str, str]:
    """Split *p* into `(root, ext)` where *ext* starts at the last dot of
    the final component, ignoring leading dots. `root + ext == p`."""
    s: str = _p(p)
    sep_index: int = s.rfind(sep)
    dot_index: int = s.rfind(extsep)
    if dot_index > sep_index:
        filename_index: int = sep_index + 1
        while filename_index < dot_index:
            if s[filename_index:filename_index + 1] != extsep:
                return (s[:dot_index], s[dot_index:])
            filename_index = filename_index + 1
    return (s, "")


def splitdrive(p: PathLike) -> tuple[str, str]:
    """On POSIX the drive is always empty: returns `("", p)`. On Windows it is `C:` or `//host/share`."""
    s: str = _p(p)
    if _WINDOWS:
        parts: tuple[str, str, str] = _nt_splitroot(s)
        return (parts[0], parts[1] + parts[2])
    return ("", s)


def splitroot(p: PathLike) -> tuple[str, str, str]:
    """Split *p* into `(drive, root, tail)`. *drive* is always `""` on
    POSIX; *root* is `""`, `"/"`, or (for exactly two leading slashes)
    `"//"`. On Windows the drive is `C:` or `//host/share` and the root `/` (`ntpath.splitroot`)."""
    s: str = _p(p)
    if _WINDOWS:
        return _nt_splitroot(s)
    if s[:1] != sep:
        return ("", "", s)
    if s[1:2] != sep or s[2:3] == sep:
        return ("", sep, s[1:])
    return ("", s[:2], s[2:])


def basename(p: PathLike) -> str:
    """The final component of *p* -- `split(p)[1]`."""
    s: str = _p(p)
    if _WINDOWS:
        return _nt_split(s)[1]
    i: int = s.rfind(sep) + 1
    return s[i:]


def dirname(p: PathLike) -> str:
    """The directory component of *p* -- `split(p)[0]`."""
    s: str = _p(p)
    if _WINDOWS:
        return _nt_split(s)[0]
    i: int = s.rfind(sep) + 1
    head: str = s[:i]
    if head != "" and head.strip(sep) != "":
        head = head.rstrip(sep)
    return head


def normpath(path: PathLike) -> str:
    """Collapse `A//B`, `A/./B`, and `A/foo/../B` to `A/B`. May change the
    meaning of a path that crosses a symlink."""
    s: str = _p(path)
    if s == "":
        return curdir
    if _WINDOWS:
        return _nt_normpath(s)
    root: tuple[str, str, str] = splitroot(s)
    initial_slashes: str = root[1]
    rest: str = root[2]
    comps: list[str] = rest.split(sep)
    new_comps: list[str] = []
    for comp in comps:
        if comp == "" or comp == curdir:
            continue
        if comp != pardir:
            new_comps.append(comp)
        elif initial_slashes == "" and len(new_comps) == 0:
            new_comps.append(comp)
        elif len(new_comps) != 0 and new_comps[len(new_comps) - 1] == pardir:
            new_comps.append(comp)
        elif len(new_comps) != 0:
            new_comps.pop()
    joined: str = initial_slashes + sep.join(new_comps)
    if joined == "":
        return curdir
    return joined


def abspath(path: PathLike) -> str:
    """Normalize *path* and make it absolute, prepending `os.getcwd()` if
    it is relative."""
    s: str = _p(path)
    absolute: bool = s.startswith(sep)
    if _WINDOWS:
        absolute = isabs(s)
    if not absolute:
        s = join(os.getcwd(), s)
    return normpath(s)


@__noexcept__
def _is_windows() -> bool:
    return __emit_cpp__[bool]("""
    [&]() -> bool {
#ifdef _WIN32
        return true;
#else
        return false;
#endif
    }()
    """)


_WINDOWS: bool = _is_windows()


def _p(path: PathLike) -> str:
    """`os.fspath(path)`, with Windows' backslashes turned into `/` -- NatPy's path model is POSIX-shaped on
    every platform (see the module docstring), and Windows accepts `/` everywhere."""
    text: str = os.fspath(path)
    if _WINDOWS:
        return text.replace("\\", "/")
    return text


def _is_drive_letter(c: str) -> bool:
    return (c >= "a" and c <= "z") or (c >= "A" and c <= "Z")


def _nt_splitroot(s: str) -> tuple[str, str, str]:
    """ntpath.splitroot for a path whose separators are all `/`: `C:`, `//host/share` or nothing as the
    drive, `/` or nothing as the root."""
    if len(s) >= 2 and s[1:2] == ":" and _is_drive_letter(s[0:1]):
        rest: str = s[2:]
        if rest[:1] == "/":
            return (s[:2], "/", rest[1:])
        return (s[:2], "", rest)
    if s[:2] == "//" and s[2:3] != "/":
        host_end: int = s.find("/", 2)
        if host_end > 2:
            share_end: int = s.find("/", host_end + 1)
            if share_end < 0:
                share_end = len(s)
            if share_end > host_end + 1:
                unc_rest: str = s[share_end:]
                if unc_rest[:1] == "/":
                    return (s[:share_end], "/", unc_rest[1:])
                return (s[:share_end], "", unc_rest)
    if s[:1] == "/":
        return ("", "/", s[1:])
    return ("", "", s)


def _nt_join(first: str, rest: list[str]) -> str:
    """ntpath.join over `/`-separated text."""
    parts: tuple[str, str, str] = _nt_splitroot(first)
    result_drive: str = parts[0]
    result_root: str = parts[1]
    result_path: str = parts[2]
    for b in rest:
        p: tuple[str, str, str] = _nt_splitroot(b)
        if p[1] != "":
            if p[0] != "" or result_drive == "":
                result_drive = p[0]
            result_root = p[1]
            result_path = p[2]
            continue
        if p[0] != "" and p[0] != result_drive:
            if p[0].lower() != result_drive.lower():
                result_drive = p[0]
                result_root = p[1]
                result_path = p[2]
                continue
            result_drive = p[0]
        if result_path != "" and result_path[-1:] != "/":
            result_path = result_path + "/"
        result_path = result_path + p[2]
    if result_path != "" and result_root == "" and result_drive != "" and result_drive[-1:] != ":" and result_drive[-1:] != "/":
        return result_drive + "/" + result_path
    return result_drive + result_root + result_path


def _nt_split(s: str) -> tuple[str, str]:
    parts: tuple[str, str, str] = _nt_splitroot(s)
    tail_path: str = parts[2]
    i: int = tail_path.rfind("/") + 1
    return (parts[0] + parts[1] + tail_path[:i].rstrip("/"), tail_path[i:])


def _nt_normpath(s: str) -> str:
    parts: tuple[str, str, str] = _nt_splitroot(s)
    new_comps: list[str] = []
    for comp in parts[2].split("/"):
        if comp == "" or comp == ".":
            continue
        if comp != "..":
            new_comps.append(comp)
        elif len(new_comps) != 0 and new_comps[len(new_comps) - 1] != "..":
            new_comps.pop()
        elif parts[1] == "":
            new_comps.append(comp)
    joined: str = parts[0] + parts[1] + "/".join(new_comps)
    if joined == "":
        return "."
    return joined


# `os.pathsep` / `os.devnull` follow the host, like `os`'s own.
pathsep: str = ";" if _is_windows() else ":"
devnull: str = "nul" if _is_windows() else "/dev/null"


def _home_directory() -> str | None:
    """The home directory the environment names, or `None`: `HOME` on POSIX (the password database is not
    consulted), `USERPROFILE` or `HOMEDRIVE` + `HOMEPATH` on Windows."""
    if _is_windows():
        profile: str | None = os.getenv("USERPROFILE")
        if profile is not None and profile != "":
            return profile
        drive: str | None = os.getenv("HOMEDRIVE")
        homepath: str | None = os.getenv("HOMEPATH")
        if drive is not None and homepath is not None and homepath != "":
            return drive + homepath
        return None
    home: str | None = os.getenv("HOME")
    if home is not None and home != "":
        return home
    return None


def expanduser(path: PathLike) -> str:
    """Replace a leading `~` with the home directory (`_home_directory`). The `~user` form, and a path
    whose home directory cannot be determined, are returned unchanged."""
    s: str = os.fspath(path)
    if not s.startswith("~"):
        return s
    windows: bool = _is_windows()
    i: int = 1
    n: int = len(s)
    while i < n and s[i:i + 1] != sep and not (windows and s[i:i + 1] == "\\"):
        i += 1
    if i != 1:
        return s
    home: str | None = _home_directory()
    if home is None:
        return s
    trimmed: str = home.rstrip("/")
    if windows:
        trimmed = home.rstrip("/\\")
    result: str = trimmed + s[i:]
    if result == "":
        return sep
    return result


def commonprefix(m: list[str]) -> str:
    """The longest common leading substring of every string in *m*
    (character-wise, not path-aware). `""` for an empty list."""
    if len(m) == 0:
        return ""
    prefix: str = m[0]
    for s in m:
        if len(s) < len(prefix):
            prefix = prefix[:len(s)]
        i: int = 0
        while i < len(prefix):
            if prefix[i] != s[i]:
                prefix = prefix[:i]
                break
            i = i + 1
    return prefix


def commonpath(paths: list[str]) -> str:
    """The longest common sub-path of *paths* (component-wise). Raises
    `ValueError` for an empty sequence or a mix of absolute and relative
    paths.

    Takes `list[str]`, not `list[PathLike]`: NatPy's `list[T]` is
    invariant, so a `list[PathLike]` parameter would reject an ordinary
    `list[str]` literal at the call site -- unlike a single-`PathLike`
    parameter, which any `str` argument upcasts to individually."""
    if len(paths) == 0:
        raise ValueError("commonpath() arg is an empty sequence")
    strs: list[str] = paths
    first_abs: bool = strs[0].startswith(sep)
    for s in strs:
        if s.startswith(sep) != first_abs:
            raise ValueError("Can't mix absolute and relative paths")
    split_paths: list[list[str]] = []
    for s in strs:
        comps: list[str] = []
        for c in s.split(sep):
            if c != "" and c != curdir:
                comps.append(c)
        split_paths.append(comps)
    common: list[str] = split_paths[0]
    for comps in split_paths:
        limit: int = len(common)
        if len(comps) < limit:
            limit = len(comps)
        k: int = 0
        while k < limit:
            if common[k] != comps[k]:
                break
            k = k + 1
        common = common[:k]
    prefix: str = ""
    if first_abs:
        prefix = sep
    return prefix + sep.join(common)


def relpath(path: PathLike, start: PathLike | None = None) -> str:
    """A version of *path* relative to *start* (default: the current
    directory). Pure string computation over `abspath` -- no filesystem
    access."""
    p: str = _p(path)
    if p == "":
        raise ValueError("no path specified")
    s: str = curdir
    if start is not None:
        s = _p(start)
    start_tail: str = abspath(s).lstrip(sep)
    path_tail: str = abspath(p).lstrip(sep)
    start_list: list[str] = []
    if start_tail != "":
        start_list = start_tail.split(sep)
    path_list: list[str] = []
    if path_tail != "":
        path_list = path_tail.split(sep)
    limit: int = len(start_list)
    if len(path_list) < limit:
        limit = len(path_list)
    i: int = 0
    while i < limit:
        if start_list[i] != path_list[i]:
            break
        i = i + 1
    rel_list: list[str] = []
    j: int = i
    while j < len(start_list):
        rel_list.append(pardir)
        j = j + 1
    k: int = i
    while k < len(path_list):
        rel_list.append(path_list[k])
        k = k + 1
    if len(rel_list) == 0:
        return curdir
    return sep.join(rel_list)


# --- filesystem queries (stat-based) -------------------------------------- #

def exists(path: PathLike) -> bool:
    """True if *path* refers to an existing path. False for a broken
    symlink."""
    try:
        os.stat(path)
    except OSError:
        return False
    return True


def lexists(path: PathLike) -> bool:
    """True if *path* refers to an existing path, including a broken
    symlink."""
    try:
        os.lstat(path)
    except OSError:
        return False
    return True


def isdir(path: PathLike) -> bool:
    """True if *path* is an existing directory (symlinks followed)."""
    try:
        st: os.stat_result = os.stat(path)
        return S_ISDIR(st.st_mode)
    except OSError:
        return False


def isfile(path: PathLike) -> bool:
    """True if *path* is an existing regular file (symlinks followed)."""
    try:
        st: os.stat_result = os.stat(path)
        return S_ISREG(st.st_mode)
    except OSError:
        return False


def islink(path: PathLike) -> bool:
    """True if *path* is a symbolic link (never followed). Always False on
    Windows, where `os.lstat` cannot see one."""
    try:
        st: os.stat_result = os.lstat(path)
        return S_ISLNK(st.st_mode)
    except OSError:
        return False


def isjunction(path: PathLike) -> bool:
    """Junctions are not supported on this platform: always False (still
    validates *path* through `fspath`)."""
    os.fspath(path)
    return False


def isdevdrive(path: PathLike) -> bool:
    """Dev Drives are not supported on this platform: always False."""
    os.fspath(path)
    return False


def getsize(filename: PathLike) -> int:
    """The size of *filename* in bytes, from `os.stat`."""
    return os.stat(filename).st_size


def getmtime(filename: PathLike) -> float:
    """The last-modification time of *filename*, from `os.stat`."""
    return os.stat(filename).st_mtime


def getatime(filename: PathLike) -> float:
    """The last-access time of *filename*, from `os.stat`."""
    return os.stat(filename).st_atime


def getctime(filename: PathLike) -> float:
    """The metadata-change time of *filename* (creation time on Windows),
    from `os.stat`."""
    return os.stat(filename).st_ctime


def samestat(s1: os.stat_result, s2: os.stat_result) -> bool:
    """True if two `stat_result`s describe the same file (same inode and
    device)."""
    return s1.st_ino == s2.st_ino and s1.st_dev == s2.st_dev


def samefile(f1: PathLike, f2: PathLike) -> bool:
    """True if *f1* and *f2* refer to the same file. Raises `OSError` if
    either `os.stat` call fails."""
    return samestat(os.stat(f1), os.stat(f2))
