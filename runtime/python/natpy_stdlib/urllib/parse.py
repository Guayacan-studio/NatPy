# Portions derived from CPython 3.14 (Lib/urllib/parse.py), Copyright (c) 2001 Python Software Foundation;
# All Rights Reserved. Used under the PSF License Agreement Version 2: see NOTICE.
"""urllib.parse -- URL parsing and quoting (docs/05-stdlib/modules.md's `urllib.parse` row).

CPython 3.14's `Lib/urllib/parse.py` for `str` URLs, ported to ordinary NatPy
Python: percent-encoding (``quote``, ``quote_plus``, ``quote_from_bytes``,
``unquote``, ``unquote_plus``, ``unquote_to_bytes``), query strings
(``urlencode``, ``parse_qs``, ``parse_qsl``) and URL splitting and joining
(``urlsplit``, ``urlparse``, ``urlunsplit``, ``urlunparse``, ``urljoin``,
``urldefrag``). Results are CPython's for the same input.

Deviations:

- ``SplitResult`` / ``ParseResult`` / ``DefragResult`` are ordinary classes
  with the same attribute names (``scheme``, ``netloc``, ``path``,
  ``params``, ``query``, ``fragment``, plus ``username`` / ``password`` /
  ``hostname`` / ``port`` and ``geturl()``), not named tuples: they cannot be
  unpacked or indexed. ``urlunparse`` / ``urlunsplit`` take such a result.
- ``bytes`` URLs are not accepted (``str`` only).
- ``urlencode`` takes a ``Mapping[str, object]`` (values converted with ``str()``); a list of ``(key, value)``
  pairs is ``urlencode_pairs`` (one static signature cannot take both); ``doseq=True`` is ``ValueError``.
- The IPv6-literal and NFKC netloc validations of ``urlsplit`` are not done;
  an unbalanced bracket is still ``ValueError``.
"""
from __future__ import annotations

from typing import Callable, Final, Mapping


_ALWAYS_SAFE: Final[str] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-~"
_HEXDIGITS: Final[str] = "0123456789ABCDEF"
_SCHEME_CHARS: Final[str] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-."
_USES_RELATIVE: Final[list[str]] = [
    "", "ftp", "http", "gopher", "nntp", "imap", "wais", "file", "https", "shttp", "mms", "prospero", "rtsp",
    "rtsps", "rtspu", "sftp", "svn", "svn+ssh", "ws", "wss",
]
_USES_NETLOC: Final[list[str]] = [
    "", "ftp", "http", "gopher", "nntp", "telnet", "imap", "wais", "file", "mms", "https", "shttp", "snews",
    "prospero", "rtsp", "rtsps", "rtspu", "rsync", "svn", "svn+ssh", "sftp", "nfs", "git", "git+ssh", "ws",
    "wss", "itms-services",
]
_USES_PARAMS: Final[list[str]] = [
    "", "ftp", "hdl", "prospero", "http", "imap", "https", "shttp", "rtsp", "rtsps", "rtspu", "sip", "sips", "mms",
    "sftp", "tel",
]
_UNSAFE_URL_CHARS: Final[str] = "\t\r\n"
_C0_CONTROL_OR_SPACE: Final[str] = "\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\x0c\r\x0e\x0f\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1b\x1c\x1d\x1e\x1f "


# --- percent-encoding ----------------------------------------------------------


def quote_from_bytes(data: bytes, safe: str = "/") -> str:
    """Percent-encode *data*, leaving ASCII letters, digits, ``_.-~`` and the characters of *safe* as they are."""
    safe_bytes: bytes = safe.encode("ascii")
    out: list[str] = []
    for b in data:
        c: str = chr(b)
        if b < 128 and (c in _ALWAYS_SAFE or b in safe_bytes):
            out.append(c)
        else:
            out.append("%")
            out.append(_HEXDIGITS[b >> 4])
            out.append(_HEXDIGITS[b & 15])
    return "".join(out)


def quote(string: str, safe: str = "/", encoding: str = "utf-8", errors: str = "strict") -> str:
    """Percent-encode *string* (its *encoding* bytes) with `quote_from_bytes`."""
    return quote_from_bytes(string.encode(encoding, errors), safe)


def quote_plus(string: str, safe: str = "", encoding: str = "utf-8", errors: str = "strict") -> str:
    """Like `quote`, but a space becomes ``+`` (and a literal ``+`` is encoded)."""
    if " " not in string:
        return quote(string, safe, encoding, errors)
    safe_plus: str = safe + " "
    return quote(string, safe_plus, encoding, errors).replace(" ", "+")


def _hex_value(c: int) -> int:
    if c >= 48 and c <= 57:
        return c - 48
    if c >= 97 and c <= 102:
        return c - 87
    if c >= 65 and c <= 70:
        return c - 55
    return -1


def unquote_to_bytes(string: str) -> bytes:
    """Replace each valid ``%XX`` of *string* by its byte; other text is its UTF-8 bytes."""
    raw: bytes = string.encode("utf-8")
    out: bytearray = bytearray()
    n: int = len(raw)
    i: int = 0
    while i < n:
        b: int = raw[i]
        if b == 37 and i + 2 < n and _hex_value(raw[i + 1]) >= 0 and _hex_value(raw[i + 2]) >= 0:
            out.append(_hex_value(raw[i + 1]) * 16 + _hex_value(raw[i + 2]))
            i += 3
        else:
            out.append(b)
            i += 1
    return bytes(out)


def unquote(string: str, encoding: str = "utf-8", errors: str = "replace") -> str:
    """Replace ``%XX`` escapes by the characters their bytes decode to (invalid UTF-8 becomes U+FFFD)."""
    if "%" not in string:
        return string
    return unquote_to_bytes(string).decode(encoding, errors)


def unquote_plus(string: str, encoding: str = "utf-8", errors: str = "replace") -> str:
    """Like `unquote`, but ``+`` is a space."""
    return unquote(string.replace("+", " "), encoding, errors)


# --- query strings -------------------------------------------------------------


def urlencode(
    query: Mapping[str, object],
    doseq: bool = False,
    safe: str = "",
    encoding: str | None = None,
    errors: str | None = None,
    quote_via: Callable[[str, str, str, str], str] | None = None,
) -> str:
    """Encode a mapping as ``key=value&key=value`` (values via ``str()``). *quote_via* is `quote_plus` unless
    given; *doseq* is not supported. A sequence of ``(key, value)`` pairs goes through `urlencode_pairs`."""
    if doseq:
        raise ValueError("urlencode(doseq=True) is not supported")
    enc: str = "utf-8" if encoding is None else encoding
    err: str = "strict" if errors is None else errors
    parts: list[str] = []
    for key in query:
        parts.append(_encode_pair(key, str(query[key]), safe, enc, err, quote_via))
    return "&".join(parts)


def urlencode_pairs(
    query: list[tuple[str, str]],
    doseq: bool = False,
    safe: str = "",
    encoding: str | None = None,
    errors: str | None = None,
    quote_via: Callable[[str, str, str, str], str] | None = None,
) -> str:
    """`urlencode` of a list of ``(key, value)`` pairs, in order (CPython's `urlencode` takes either; a single
    static signature cannot)."""
    if doseq:
        raise ValueError("urlencode(doseq=True) is not supported")
    enc: str = "utf-8" if encoding is None else encoding
    err: str = "strict" if errors is None else errors
    parts: list[str] = []
    for pair in query:
        parts.append(_encode_pair(pair[0], pair[1], safe, enc, err, quote_via))
    return "&".join(parts)


def _encode_pair(key: str, value: str, safe: str, encoding: str, errors: str, quote_via: Callable[[str, str, str, str], str] | None) -> str:
    if quote_via is None:
        return quote_plus(key, safe, encoding, errors) + "=" + quote_plus(value, safe, encoding, errors)
    return quote_via(key, safe, encoding, errors) + "=" + quote_via(value, safe, encoding, errors)


def parse_qsl(qs: str, keep_blank_values: bool = False, strict_parsing: bool = False, encoding: str = "utf-8", errors: str = "replace", max_num_fields: int | None = None, separator: str = "&") -> list[tuple[str, str]]:
    """Parse a query string into a list of ``(name, value)`` pairs (``+`` and ``%XX`` decoded)."""
    if not separator or not isinstance(separator, str):
        raise ValueError("Separator must be of type string or bytes.")
    result: list[tuple[str, str]] = []
    if qs == "":
        return result
    fields: list[str] = qs.split(separator)
    if max_num_fields is not None and len(fields) > max_num_fields:
        raise ValueError("Max number of fields exceeded")
    for field in fields:
        if field == "" and not strict_parsing:
            continue
        name: str = field
        value: str = ""
        has_equals: bool = "=" in field
        if has_equals:
            head: tuple[str, str, str] = field.partition("=")
            name = head[0]
            value = head[2]
        if not has_equals:
            if strict_parsing:
                raise ValueError("bad query field: " + repr(field))
            if keep_blank_values:
                value = ""
            else:
                continue
        if len(value) != 0 or keep_blank_values:
            result.append((unquote_plus(name, encoding, errors), unquote_plus(value, encoding, errors)))
    return result


def parse_qs(qs: str, keep_blank_values: bool = False, strict_parsing: bool = False, encoding: str = "utf-8", errors: str = "replace", max_num_fields: int | None = None, separator: str = "&") -> dict[str, list[str]]:
    """Parse a query string into a dict from name to the list of its values."""
    result: dict[str, list[str]] = {}
    for pair in parse_qsl(qs, keep_blank_values, strict_parsing, encoding, errors, max_num_fields, separator):
        if pair[0] in result:
            result[pair[0]].append(pair[1])
        else:
            result[pair[0]] = [pair[1]]
    return result


# --- splitting and joining ---------------------------------------------------------


class SplitResult:
    """``urlsplit``'s result: ``scheme``, ``netloc``, ``path``, ``query``, ``fragment``."""

    scheme: str
    netloc: str
    path: str
    query: str
    fragment: str

    def __init__(self, scheme: str, netloc: str, path: str, query: str, fragment: str) -> None:
        self.scheme = scheme
        self.netloc = netloc
        self.path = path
        self.query = query
        self.fragment = fragment

    def geturl(self) -> str:
        return urlunsplit(self)

    @property
    def username(self) -> str | None:
        return _userinfo(self.netloc)[0]

    @property
    def password(self) -> str | None:
        return _userinfo(self.netloc)[1]

    @property
    def hostname(self) -> str | None:
        return _hostname(self.netloc)

    @property
    def port(self) -> int | None:
        return _port(self.netloc)


class ParseResult:
    """``urlparse``'s result: ``scheme``, ``netloc``, ``path``, ``params``, ``query``, ``fragment``."""

    scheme: str
    netloc: str
    path: str
    params: str
    query: str
    fragment: str

    def __init__(self, scheme: str, netloc: str, path: str, params: str, query: str, fragment: str) -> None:
        self.scheme = scheme
        self.netloc = netloc
        self.path = path
        self.params = params
        self.query = query
        self.fragment = fragment

    def geturl(self) -> str:
        return urlunparse(self)

    @property
    def username(self) -> str | None:
        return _userinfo(self.netloc)[0]

    @property
    def password(self) -> str | None:
        return _userinfo(self.netloc)[1]

    @property
    def hostname(self) -> str | None:
        return _hostname(self.netloc)

    @property
    def port(self) -> int | None:
        return _port(self.netloc)


class DefragResult:
    """``urldefrag``'s result: ``url`` and ``fragment``."""

    url: str
    fragment: str

    def __init__(self, url: str, fragment: str) -> None:
        self.url = url
        self.fragment = fragment

    def geturl(self) -> str:
        if self.fragment != "":
            return self.url + "#" + self.fragment
        return self.url


def _userinfo(netloc: str) -> tuple[str | None, str | None]:
    parts: tuple[str, str, str] = netloc.rpartition("@")
    if parts[1] == "":
        return (None, None)
    pair: tuple[str, str, str] = parts[0].partition(":")
    if pair[1] == "":
        return (pair[0], None)
    return (pair[0], pair[2])


def _hostinfo(netloc: str) -> tuple[str, str]:
    """``(hostname, port)`` as written (``port`` is ``""`` when absent), like CPython's `_hostinfo`."""
    hostinfo: str = netloc.rpartition("@")[2]
    opening: tuple[str, str, str] = hostinfo.partition("[")
    if opening[1] != "":
        closing: tuple[str, str, str] = opening[2].partition("]")
        after: tuple[str, str, str] = closing[2].partition(":")
        return (closing[0], after[2])
    pair: tuple[str, str, str] = hostinfo.partition(":")
    return (pair[0], pair[2])


def _hostname(netloc: str) -> str | None:
    hostname: str = _hostinfo(netloc)[0]
    if hostname == "":
        return None
    zoned: tuple[str, str, str] = hostname.partition("%")
    return zoned[0].lower() + zoned[1] + zoned[2]


def _port(netloc: str) -> int | None:
    port_text: str = _hostinfo(netloc)[1]
    if port_text == "":
        return None
    if not port_text.isdigit() or not port_text.isascii():
        raise ValueError("Port could not be cast to integer value as " + repr(port_text))
    value: int = int(port_text)
    if value > 65535:
        raise ValueError("Port out of range 0-65535")
    return value


def _split_netloc(url: str, start: int) -> tuple[str, str]:
    delim: int = len(url)
    for c in "/?#":
        found: int = url.find(c, start)
        if found >= 0 and found < delim:
            delim = found
    return (url[start:delim], url[delim:])


def _split(url_in: str, scheme_in: str | None, allow_fragments: bool) -> tuple[str | None, str | None, str, str | None, str | None]:
    """CPython's `_urlsplit`: components that are absent are `None` (not `""`)."""
    url: str = url_in.lstrip(_C0_CONTROL_OR_SPACE)
    for unsafe in _UNSAFE_URL_CHARS:
        url = url.replace(unsafe, "")
    scheme: str | None = scheme_in
    if scheme_in is not None:
        cleaned: str = scheme_in.strip(_C0_CONTROL_OR_SPACE)
        for unsafe2 in _UNSAFE_URL_CHARS:
            cleaned = cleaned.replace(unsafe2, "")
        scheme = cleaned
    netloc: str | None = None
    query: str | None = None
    fragment: str | None = None
    i: int = url.find(":")
    if i > 0 and url[0:1].isascii() and url[0:1].isalpha():
        valid: bool = True
        for c in url[:i]:
            if c not in _SCHEME_CHARS:
                valid = False
                break
        if valid:
            scheme = url[:i].lower()
            url = url[i + 1:]
    if url[:2] == "//":
        split: tuple[str, str] = _split_netloc(url, 2)
        netloc = split[0]
        url = split[1]
        if ("[" in netloc and "]" not in netloc) or ("]" in netloc and "[" not in netloc):
            raise ValueError("Invalid IPv6 URL")
    if allow_fragments and "#" in url:
        head: tuple[str, str, str] = url.partition("#")
        url = head[0]
        fragment = head[2]
    if "?" in url:
        head2: tuple[str, str, str] = url.partition("?")
        url = head2[0]
        query = head2[2]
    return (scheme, netloc, url, query, fragment)


def _unsplit(scheme: str | None, netloc: str | None, url_in: str, query: str | None, fragment: str | None) -> str:
    url: str = url_in
    if netloc is not None:
        if url != "" and url[:1] != "/":
            url = "/" + url
        url = "//" + netloc + url
    elif url[:2] == "//":
        url = "//" + url
    if scheme is not None and scheme != "":
        url = scheme + ":" + url
    if query is not None:
        url = url + "?" + query
    if fragment is not None:
        url = url + "#" + fragment
    return url


def urlsplit(url: str, scheme: str = "", allow_fragments: bool = True) -> SplitResult:
    """Split *url* into ``scheme://netloc/path?query#fragment``."""
    parts: tuple[str | None, str | None, str, str | None, str | None] = _split(url, scheme, allow_fragments)
    return SplitResult(
        _or_empty(parts[0]), _or_empty(parts[1]), parts[2], _or_empty(parts[3]), _or_empty(parts[4])
    )


def _or_empty(value: str | None) -> str:
    if value is None:
        return ""
    return value


def _split_params(url: str) -> tuple[str, str]:
    """``path;params`` -> ``(path, params)``, the ``;`` taken from the last segment only."""
    if ";" in url:
        slash: int = url.rfind("/")
        i: int = url.find(";", slash + 1 if slash >= 0 else 0)
        if i < 0:
            return (url, "")
        return (url[:i], url[i + 1:])
    return (url, "")


def urlparse(url: str, scheme: str = "", allow_fragments: bool = True) -> ParseResult:
    """Split *url* like `urlsplit` and separate ``;params`` from the path (for schemes that use them)."""
    split: SplitResult = urlsplit(url, scheme, allow_fragments)
    path: str = split.path
    params: str = ""
    if split.scheme in _USES_PARAMS and ";" in path:
        pair: tuple[str, str] = _split_params(path)
        path = pair[0]
        params = pair[1]
    return ParseResult(split.scheme, split.netloc, path, params, split.query, split.fragment)


def _unsplit_checked(scheme: str, netloc_in: str, url: str, query: str, fragment: str) -> str:
    netloc: str | None = netloc_in
    if netloc_in == "":
        if scheme != "" and scheme in _USES_NETLOC and (url == "" or url[:1] == "/"):
            netloc = ""
        else:
            netloc = None
    scheme_part: str | None = scheme if scheme != "" else None
    query_part: str | None = query if query != "" else None
    fragment_part: str | None = fragment if fragment != "" else None
    return _unsplit(scheme_part, netloc, url, query_part, fragment_part)


def urlunsplit(components: SplitResult) -> str:
    """Join a `SplitResult` back into a URL."""
    return _unsplit_checked(components.scheme, components.netloc, components.path, components.query, components.fragment)


def urlunparse(components: ParseResult) -> str:
    """Join a `ParseResult` back into a URL."""
    url: str = components.path
    if components.params != "":
        url = url + ";" + components.params
    return _unsplit_checked(components.scheme, components.netloc, url, components.query, components.fragment)


def urljoin(base: str, url: str, allow_fragments: bool = True) -> str:
    """Resolve *url* against *base* (RFC 3986)."""
    if base == "":
        return url
    if url == "":
        return base
    bparts: tuple[str | None, str | None, str, str | None, str | None] = _split(base, None, allow_fragments)
    parts: tuple[str | None, str | None, str, str | None, str | None] = _split(url, None, allow_fragments)
    bscheme: str = _or_empty(bparts[0])
    scheme_opt: str | None = parts[0]
    scheme: str = bscheme
    if scheme_opt is not None:
        scheme = scheme_opt
    if scheme != bscheme or (scheme != "" and scheme not in _USES_RELATIVE):
        return url
    netloc: str | None = parts[1]
    path: str = parts[2]
    query: str | None = parts[3]
    fragment: str | None = parts[4]
    if scheme == "" or scheme in _USES_NETLOC:
        if netloc is not None and netloc != "":
            return _unsplit(scheme if scheme != "" else None, netloc, path, query, fragment)
        netloc = bparts[1]
    if path == "":
        path = bparts[2]
        if query is None:
            query = bparts[3]
            if fragment is None:
                fragment = bparts[4]
        return _unsplit(scheme if scheme != "" else None, netloc, path, query, fragment)
    base_parts: list[str] = bparts[2].split("/")
    if base_parts[len(base_parts) - 1] != "":
        base_parts.pop()
    segments: list[str] = []
    if path[:1] == "/":
        segments = path.split("/")
    else:
        merged: list[str] = []
        merged.extend(base_parts)
        merged.extend(path.split("/"))
        segments.append(merged[0])
        k: int = 1
        while k < len(merged) - 1:
            if merged[k] != "":
                segments.append(merged[k])
            k += 1
        if len(merged) > 1:
            segments.append(merged[len(merged) - 1])
    resolved: list[str] = []
    for seg in segments:
        if seg == "..":
            if len(resolved) > 0:
                resolved.pop()
        elif seg == ".":
            continue
        else:
            resolved.append(seg)
    last: str = segments[len(segments) - 1]
    if last == "." or last == "..":
        resolved.append("")
    joined: str = "/".join(resolved)
    if joined == "":
        joined = "/"
    return _unsplit(scheme if scheme != "" else None, netloc, joined, query, fragment)


def urldefrag(url: str) -> DefragResult:
    """Remove the fragment from *url*: ``DefragResult(url without fragment, fragment)``."""
    if "#" in url:
        parts: tuple[str | None, str | None, str, str | None, str | None] = _split(url, None, True)
        return DefragResult(_unsplit(parts[0], parts[1], parts[2], parts[3], None), _or_empty(parts[4]))
    return DefragResult(url, "")
