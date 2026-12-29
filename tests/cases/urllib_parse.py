# natpy-test: kind=case expect=run
# summary: urllib.parse against the CPython oracle: quote/quote_plus/unquote/unquote_plus/unquote_to_bytes,
#          urlencode/parse_qs/parse_qsl, urlsplit/urlparse/urlunsplit/urlunparse (components, userinfo/host/port,
#          scheme lowercasing, control-character stripping), urljoin (the RFC 3986 reference cases) and urldefrag
# exercises: runtime/python/natpy_stdlib/urllib/parse.py
#
# The literals are what a live CPython computes; the harness oracle re-runs the file under CPython as well.

from __future__ import annotations
import urllib.parse as up
from test_registry import ITestRegistry


def test_quote_and_unquote() -> None:
    assert up.quote('abc def') == 'abc%20def'
    assert up.quote('abc def', '') == 'abc%20def'
    assert up.quote('abc def', '/:') == 'abc%20def'
    assert up.quote_plus('abc def') == 'abc+def'
    assert up.unquote('abc%20def') == 'abc def'
    assert up.unquote_plus('abc+def') == 'abc def'
    assert up.quote('a/b/c') == 'a/b/c'
    assert up.quote('a/b/c', '') == 'a%2Fb%2Fc'
    assert up.quote('a/b/c', '/:') == 'a/b/c'
    assert up.quote_plus('a/b/c') == 'a%2Fb%2Fc'
    assert up.unquote('a/b/c') == 'a/b/c'
    assert up.unquote_plus('a%2Fb%2Fc') == 'a/b/c'
    assert up.quote('caf\xe9 \u4e2d\u6587') == 'caf%C3%A9%20%E4%B8%AD%E6%96%87'
    assert up.quote('caf\xe9 \u4e2d\u6587', '') == 'caf%C3%A9%20%E4%B8%AD%E6%96%87'
    assert up.quote('caf\xe9 \u4e2d\u6587', '/:') == 'caf%C3%A9%20%E4%B8%AD%E6%96%87'
    assert up.quote_plus('caf\xe9 \u4e2d\u6587') == 'caf%C3%A9+%E4%B8%AD%E6%96%87'
    assert up.unquote('caf%C3%A9%20%E4%B8%AD%E6%96%87') == 'caf\xe9 \u4e2d\u6587'
    assert up.unquote_plus('caf%C3%A9+%E4%B8%AD%E6%96%87') == 'caf\xe9 \u4e2d\u6587'
    assert up.quote('~tilde_-.') == '~tilde_-.'
    assert up.quote('~tilde_-.', '') == '~tilde_-.'
    assert up.quote('~tilde_-.', '/:') == '~tilde_-.'
    assert up.quote_plus('~tilde_-.') == '~tilde_-.'
    assert up.unquote('~tilde_-.') == '~tilde_-.'
    assert up.unquote_plus('~tilde_-.') == '~tilde_-.'
    assert up.quote('100% sure?') == '100%25%20sure%3F'
    assert up.quote('100% sure?', '') == '100%25%20sure%3F'
    assert up.quote('100% sure?', '/:') == '100%25%20sure%3F'
    assert up.quote_plus('100% sure?') == '100%25+sure%3F'
    assert up.unquote('100%25%20sure%3F') == '100% sure?'
    assert up.unquote_plus('100%25+sure%3F') == '100% sure?'
    assert up.quote('a+b=c&d') == 'a%2Bb%3Dc%26d'
    assert up.quote('a+b=c&d', '') == 'a%2Bb%3Dc%26d'
    assert up.quote('a+b=c&d', '/:') == 'a%2Bb%3Dc%26d'
    assert up.quote_plus('a+b=c&d') == 'a%2Bb%3Dc%26d'
    assert up.unquote('a%2Bb%3Dc%26d') == 'a+b=c&d'
    assert up.unquote_plus('a%2Bb%3Dc%26d') == 'a+b=c&d'
    assert up.quote('') == ''
    assert up.quote('', '') == ''
    assert up.quote('', '/:') == ''
    assert up.quote_plus('') == ''
    assert up.unquote('') == ''
    assert up.unquote_plus('') == ''
    assert up.quote('\U0001f600') == '%F0%9F%98%80'
    assert up.quote('\U0001f600', '') == '%F0%9F%98%80'
    assert up.quote('\U0001f600', '/:') == '%F0%9F%98%80'
    assert up.quote_plus('\U0001f600') == '%F0%9F%98%80'
    assert up.unquote('%F0%9F%98%80') == '\U0001f600'
    assert up.unquote_plus('%F0%9F%98%80') == '\U0001f600'
    assert up.quote('path/with spaces/and:colon') == 'path/with%20spaces/and%3Acolon'
    assert up.quote('path/with spaces/and:colon', '') == 'path%2Fwith%20spaces%2Fand%3Acolon'
    assert up.quote('path/with spaces/and:colon', '/:') == 'path/with%20spaces/and:colon'
    assert up.quote_plus('path/with spaces/and:colon') == 'path%2Fwith+spaces%2Fand%3Acolon'
    assert up.unquote('path/with%20spaces/and%3Acolon') == 'path/with spaces/and:colon'
    assert up.unquote_plus('path%2Fwith+spaces%2Fand%3Acolon') == 'path/with spaces/and:colon'
    assert up.quote('[]{}|\\^`"<>#') == '%5B%5D%7B%7D%7C%5C%5E%60%22%3C%3E%23'
    assert up.quote('[]{}|\\^`"<>#', '') == '%5B%5D%7B%7D%7C%5C%5E%60%22%3C%3E%23'
    assert up.quote('[]{}|\\^`"<>#', '/:') == '%5B%5D%7B%7D%7C%5C%5E%60%22%3C%3E%23'
    assert up.quote_plus('[]{}|\\^`"<>#') == '%5B%5D%7B%7D%7C%5C%5E%60%22%3C%3E%23'
    assert up.unquote('%5B%5D%7B%7D%7C%5C%5E%60%22%3C%3E%23') == '[]{}|\\^`"<>#'
    assert up.unquote_plus('%5B%5D%7B%7D%7C%5C%5E%60%22%3C%3E%23') == '[]{}|\\^`"<>#'
    assert up.unquote('a%20b') == 'a b'
    assert up.unquote_plus('a%20b') == 'a b'
    assert up.unquote_to_bytes('a%20b') == b'a b'
    assert up.unquote('%e4%b8%ad') == '\u4e2d'
    assert up.unquote_plus('%e4%b8%ad') == '\u4e2d'
    assert up.unquote_to_bytes('%e4%b8%ad') == b'\xe4\xb8\xad'
    assert up.unquote('%zz%4') == '%zz%4'
    assert up.unquote_plus('%zz%4') == '%zz%4'
    assert up.unquote_to_bytes('%zz%4') == b'%zz%4'
    assert up.unquote('%') == '%'
    assert up.unquote_plus('%') == '%'
    assert up.unquote_to_bytes('%') == b'%'
    assert up.unquote('100%') == '100%'
    assert up.unquote_plus('100%') == '100%'
    assert up.unquote_to_bytes('100%') == b'100%'
    assert up.unquote('%41%42%43') == 'ABC'
    assert up.unquote_plus('%41%42%43') == 'ABC'
    assert up.unquote_to_bytes('%41%42%43') == b'ABC'
    assert up.unquote('a+b') == 'a+b'
    assert up.unquote_plus('a+b') == 'a b'
    assert up.unquote_to_bytes('a+b') == b'a+b'
    assert up.unquote('%ff') == '\ufffd'
    assert up.unquote_plus('%ff') == '\ufffd'
    assert up.unquote_to_bytes('%ff') == b'\xff'
    assert up.unquote('%c3%a9') == '\xe9'
    assert up.unquote_plus('%c3%a9') == '\xe9'
    assert up.unquote_to_bytes('%c3%a9') == b'\xc3\xa9'
    assert up.unquote('%e4%b8') == '\ufffd'
    assert up.unquote_plus('%e4%b8') == '\ufffd'
    assert up.unquote_to_bytes('%e4%b8') == b'\xe4\xb8'
    assert up.unquote('caf\xe9%20x') == 'caf\xe9 x'
    assert up.unquote_plus('caf\xe9%20x') == 'caf\xe9 x'
    assert up.unquote_to_bytes('caf\xe9%20x') == b'caf\xc3\xa9 x'
    assert up.quote_from_bytes(b'\x00\xff a/b') == '%00%FF%20a/b'
    assert up.quote('caf\u00e9', encoding='latin-1') == 'caf%E9'


def test_query_strings() -> None:
    assert up.urlencode({'a': 'b c', 'd': 'e&f'}) in ['a=b+c&d=e%26f', 'd=e%26f&a=b+c']
    assert up.urlencode({'q': 'caf\u00e9'}) == 'q=caf%C3%A9'
    assert up.urlencode({'n': 5}) == 'n=5'
    assert up.urlencode({'a': 'b c'}, quote_via=up.quote) == 'a=b%20c'
    assert up.parse_qsl('a=1&b=2&a=3') == [('a', '1'), ('b', '2'), ('a', '3')]
    assert up.parse_qs('a=1&b=2&a=3') == {'a': ['1', '3'], 'b': ['2']}
    assert up.parse_qsl('a=1&&b=') == [('a', '1')]
    assert up.parse_qs('a=1&&b=') == {'a': ['1']}
    assert up.parse_qsl('a=1&b=', True) == [('a', '1'), ('b', '')]
    assert up.parse_qs('a=1&b=', True) == {'a': ['1'], 'b': ['']}
    assert up.parse_qsl('a&b=2', True) == [('a', ''), ('b', '2')]
    assert up.parse_qs('a&b=2', True) == {'a': [''], 'b': ['2']}
    assert up.parse_qsl('a=%20b+c&d=%C3%A9') == [('a', ' b c'), ('d', '\xe9')]
    assert up.parse_qs('a=%20b+c&d=%C3%A9') == {'a': [' b c'], 'd': ['\xe9']}
    assert up.parse_qsl('') == []
    assert up.parse_qs('') == {}
    assert up.parse_qsl('x=1;y=2') == [('x', '1;y=2')]
    assert up.parse_qs('x=1;y=2') == {'x': ['1;y=2']}
    assert up.parse_qsl('k=v=w') == [('k', 'v=w')]
    assert up.parse_qs('k=v=w') == {'k': ['v=w']}
    assert up.parse_qsl('=v', True) == [('', 'v')]
    assert up.parse_qs('=v', True) == {'': ['v']}
    assert up.parse_qsl('a=1&a=2&a=3') == [('a', '1'), ('a', '2'), ('a', '3')]
    assert up.parse_qs('a=1&a=2&a=3') == {'a': ['1', '2', '3']}
    assert up.parse_qsl('x=1;y=2', False, False, 'utf-8', 'replace', None, ';') == [('x', '1'), ('y', '2')]
    bad: bool = False
    try:
        up.parse_qsl('novalue', False, True)
    except ValueError:
        bad = True
    assert bad


def test_urlsplit_and_urlparse() -> None:
    s = up.urlsplit('http://user:pw@Example.COM:8080/a/b;p1?x=1&y=2#frag')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'user:pw@Example.COM:8080', '/a/b;p1', 'x=1&y=2', 'frag')
    assert up.urlunsplit(s) == 'http://user:pw@Example.COM:8080/a/b;p1?x=1&y=2#frag'
    assert s.geturl() == 'http://user:pw@Example.COM:8080/a/b;p1?x=1&y=2#frag'
    p = up.urlparse('http://user:pw@Example.COM:8080/a/b;p1?x=1&y=2#frag')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'user:pw@Example.COM:8080', '/a/b', 'p1', 'x=1&y=2', 'frag')
    assert up.urlunparse(p) == 'http://user:pw@Example.COM:8080/a/b;p1?x=1&y=2#frag'
    assert p.username == 'user'
    assert p.password == 'pw'
    assert p.hostname == 'example.com'
    assert p.port == 8080
    s = up.urlsplit('https://example.com')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('https', 'example.com', '', '', '')
    assert up.urlunsplit(s) == 'https://example.com'
    assert s.geturl() == 'https://example.com'
    p = up.urlparse('https://example.com')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('https', 'example.com', '', '', '', '')
    assert up.urlunparse(p) == 'https://example.com'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'example.com'
    assert p.port is None
    s = up.urlsplit('https://example.com/')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('https', 'example.com', '/', '', '')
    assert up.urlunsplit(s) == 'https://example.com/'
    assert s.geturl() == 'https://example.com/'
    p = up.urlparse('https://example.com/')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('https', 'example.com', '/', '', '', '')
    assert up.urlunparse(p) == 'https://example.com/'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'example.com'
    assert p.port is None
    s = up.urlsplit('mailto:someone@example.com')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('mailto', '', 'someone@example.com', '', '')
    assert up.urlunsplit(s) == 'mailto:someone@example.com'
    assert s.geturl() == 'mailto:someone@example.com'
    p = up.urlparse('mailto:someone@example.com')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('mailto', '', 'someone@example.com', '', '', '')
    assert up.urlunparse(p) == 'mailto:someone@example.com'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('//host/path?q')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('', 'host', '/path', 'q', '')
    assert up.urlunsplit(s) == '//host/path?q'
    assert s.geturl() == '//host/path?q'
    p = up.urlparse('//host/path?q')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('', 'host', '/path', '', 'q', '')
    assert up.urlunparse(p) == '//host/path?q'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'host'
    assert p.port is None
    s = up.urlsplit('/just/a/path?x#y')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('', '', '/just/a/path', 'x', 'y')
    assert up.urlunsplit(s) == '/just/a/path?x#y'
    assert s.geturl() == '/just/a/path?x#y'
    p = up.urlparse('/just/a/path?x#y')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('', '', '/just/a/path', '', 'x', 'y')
    assert up.urlunparse(p) == '/just/a/path?x#y'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('relative/path;params?q=1')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('', '', 'relative/path;params', 'q=1', '')
    assert up.urlunsplit(s) == 'relative/path;params?q=1'
    assert s.geturl() == 'relative/path;params?q=1'
    p = up.urlparse('relative/path;params?q=1')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('', '', 'relative/path', 'params', 'q=1', '')
    assert up.urlunparse(p) == 'relative/path;params?q=1'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('file:///C:/dir/file.txt')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('file', '', '/C:/dir/file.txt', '', '')
    assert up.urlunsplit(s) == 'file:///C:/dir/file.txt'
    assert s.geturl() == 'file:///C:/dir/file.txt'
    p = up.urlparse('file:///C:/dir/file.txt')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('file', '', '/C:/dir/file.txt', '', '', '')
    assert up.urlunparse(p) == 'file:///C:/dir/file.txt'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('HTTP://EXAMPLE.com/Mixed')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'EXAMPLE.com', '/Mixed', '', '')
    assert up.urlunsplit(s) == 'http://EXAMPLE.com/Mixed'
    assert s.geturl() == 'http://EXAMPLE.com/Mixed'
    p = up.urlparse('HTTP://EXAMPLE.com/Mixed')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'EXAMPLE.com', '/Mixed', '', '', '')
    assert up.urlunparse(p) == 'http://EXAMPLE.com/Mixed'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'example.com'
    assert p.port is None
    s = up.urlsplit('ftp://[::1]:21/x')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('ftp', '[::1]:21', '/x', '', '')
    assert up.urlunsplit(s) == 'ftp://[::1]:21/x'
    assert s.geturl() == 'ftp://[::1]:21/x'
    p = up.urlparse('ftp://[::1]:21/x')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('ftp', '[::1]:21', '/x', '', '', '')
    assert up.urlunparse(p) == 'ftp://[::1]:21/x'
    assert p.username is None
    assert p.password is None
    assert p.hostname == '::1'
    assert p.port == 21
    s = up.urlsplit('http://example.com:/p')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'example.com:', '/p', '', '')
    assert up.urlunsplit(s) == 'http://example.com:/p'
    assert s.geturl() == 'http://example.com:/p'
    p = up.urlparse('http://example.com:/p')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'example.com:', '/p', '', '', '')
    assert up.urlunparse(p) == 'http://example.com:/p'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'example.com'
    assert p.port is None
    s = up.urlsplit('scheme-only:')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('scheme-only', '', '', '', '')
    assert up.urlunsplit(s) == 'scheme-only:'
    assert s.geturl() == 'scheme-only:'
    p = up.urlparse('scheme-only:')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('scheme-only', '', '', '', '', '')
    assert up.urlunparse(p) == 'scheme-only:'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('tel:+1-816-555-1212')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('tel', '', '+1-816-555-1212', '', '')
    assert up.urlunsplit(s) == 'tel:+1-816-555-1212'
    assert s.geturl() == 'tel:+1-816-555-1212'
    p = up.urlparse('tel:+1-816-555-1212')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('tel', '', '+1-816-555-1212', '', '', '')
    assert up.urlunparse(p) == 'tel:+1-816-555-1212'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('http://a.b/c?d#')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'a.b', '/c', 'd', '')
    assert up.urlunsplit(s) == 'http://a.b/c?d'
    assert s.geturl() == 'http://a.b/c?d'
    p = up.urlparse('http://a.b/c?d#')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'a.b', '/c', '', 'd', '')
    assert up.urlunparse(p) == 'http://a.b/c?d'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'a.b'
    assert p.port is None
    s = up.urlsplit('http://a.b/c?#e')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'a.b', '/c', '', 'e')
    assert up.urlunsplit(s) == 'http://a.b/c#e'
    assert s.geturl() == 'http://a.b/c#e'
    p = up.urlparse('http://a.b/c?#e')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'a.b', '/c', '', '', 'e')
    assert up.urlunparse(p) == 'http://a.b/c#e'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'a.b'
    assert p.port is None
    s = up.urlsplit('  http://spaces.example/ ')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'spaces.example', '/ ', '', '')
    assert up.urlunsplit(s) == 'http://spaces.example/ '
    assert s.geturl() == 'http://spaces.example/ '
    p = up.urlparse('  http://spaces.example/ ')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'spaces.example', '/ ', '', '', '')
    assert up.urlunparse(p) == 'http://spaces.example/ '
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'spaces.example'
    assert p.port is None
    s = up.urlsplit('http://tab\t.example/new\nline')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'tab.example', '/newline', '', '')
    assert up.urlunsplit(s) == 'http://tab.example/newline'
    assert s.geturl() == 'http://tab.example/newline'
    p = up.urlparse('http://tab\t.example/new\nline')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'tab.example', '/newline', '', '', '')
    assert up.urlunparse(p) == 'http://tab.example/newline'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'tab.example'
    assert p.port is None
    s = up.urlsplit('?query-only')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('', '', '', 'query-only', '')
    assert up.urlunsplit(s) == '?query-only'
    assert s.geturl() == '?query-only'
    p = up.urlparse('?query-only')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('', '', '', '', 'query-only', '')
    assert up.urlunparse(p) == '?query-only'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('#frag-only')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('', '', '', '', 'frag-only')
    assert up.urlunsplit(s) == '#frag-only'
    assert s.geturl() == '#frag-only'
    p = up.urlparse('#frag-only')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('', '', '', '', '', 'frag-only')
    assert up.urlunparse(p) == '#frag-only'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('', '', '', '', '')
    assert up.urlunsplit(s) == ''
    assert s.geturl() == ''
    p = up.urlparse('')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('', '', '', '', '', '')
    assert up.urlunparse(p) == ''
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('ws://h/p;x=1')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('ws', 'h', '/p;x=1', '', '')
    assert up.urlunsplit(s) == 'ws://h/p;x=1'
    assert s.geturl() == 'ws://h/p;x=1'
    p = up.urlparse('ws://h/p;x=1')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('ws', 'h', '/p;x=1', '', '', '')
    assert up.urlunparse(p) == 'ws://h/p;x=1'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'h'
    assert p.port is None
    s = up.urlsplit('http://h/p;x=1;y=2/q;z')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('http', 'h', '/p;x=1;y=2/q;z', '', '')
    assert up.urlunsplit(s) == 'http://h/p;x=1;y=2/q;z'
    assert s.geturl() == 'http://h/p;x=1;y=2/q;z'
    p = up.urlparse('http://h/p;x=1;y=2/q;z')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('http', 'h', '/p;x=1;y=2/q', 'z', '', '')
    assert up.urlunparse(p) == 'http://h/p;x=1;y=2/q;z'
    assert p.username is None
    assert p.password is None
    assert p.hostname == 'h'
    assert p.port is None
    s = up.urlsplit('1http://not-a-scheme/x')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('', '', '1http://not-a-scheme/x', '', '')
    assert up.urlunsplit(s) == '1http://not-a-scheme/x'
    assert s.geturl() == '1http://not-a-scheme/x'
    p = up.urlparse('1http://not-a-scheme/x')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('', '', '1http://not-a-scheme/x', '', '', '')
    assert up.urlunparse(p) == '1http://not-a-scheme/x'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    s = up.urlsplit('a:b')
    assert (s.scheme, s.netloc, s.path, s.query, s.fragment) == ('a', '', 'b', '', '')
    assert up.urlunsplit(s) == 'a:b'
    assert s.geturl() == 'a:b'
    p = up.urlparse('a:b')
    assert (p.scheme, p.netloc, p.path, p.params, p.query, p.fragment) == ('a', '', 'b', '', '', '')
    assert up.urlunparse(p) == 'a:b'
    assert p.username is None
    assert p.password is None
    assert p.hostname is None
    assert p.port is None
    assert up.urlsplit('//h/p', 'https').scheme == 'https'
    assert up.urlsplit('http://h/p#f', '', False).path == '/p#f'


def test_urljoin() -> None:
    assert up.urljoin('http://a/b/c/d;p?q', 'g:h') == 'g:h'
    assert up.urljoin('http://a/b/c/d;p?q', 'g') == 'http://a/b/c/g'
    assert up.urljoin('http://a/b/c/d;p?q', './g') == 'http://a/b/c/g'
    assert up.urljoin('http://a/b/c/d;p?q', 'g/') == 'http://a/b/c/g/'
    assert up.urljoin('http://a/b/c/d;p?q', '/g') == 'http://a/g'
    assert up.urljoin('http://a/b/c/d;p?q', '//g') == 'http://g'
    assert up.urljoin('http://a/b/c/d;p?q', '?y') == 'http://a/b/c/d;p?y'
    assert up.urljoin('http://a/b/c/d;p?q', 'g?y') == 'http://a/b/c/g?y'
    assert up.urljoin('http://a/b/c/d;p?q', '#s') == 'http://a/b/c/d;p?q#s'
    assert up.urljoin('http://a/b/c/d;p?q', 'g#s') == 'http://a/b/c/g#s'
    assert up.urljoin('http://a/b/c/d;p?q', 'g?y#s') == 'http://a/b/c/g?y#s'
    assert up.urljoin('http://a/b/c/d;p?q', ';x') == 'http://a/b/c/;x'
    assert up.urljoin('http://a/b/c/d;p?q', 'g;x') == 'http://a/b/c/g;x'
    assert up.urljoin('http://a/b/c/d;p?q', 'g;x?y#s') == 'http://a/b/c/g;x?y#s'
    assert up.urljoin('http://a/b/c/d;p?q', '') == 'http://a/b/c/d;p?q'
    assert up.urljoin('http://a/b/c/d;p?q', '.') == 'http://a/b/c/'
    assert up.urljoin('http://a/b/c/d;p?q', './') == 'http://a/b/c/'
    assert up.urljoin('http://a/b/c/d;p?q', '..') == 'http://a/b/'
    assert up.urljoin('http://a/b/c/d;p?q', '../') == 'http://a/b/'
    assert up.urljoin('http://a/b/c/d;p?q', '../g') == 'http://a/b/g'
    assert up.urljoin('http://a/b/c/d;p?q', '../..') == 'http://a/'
    assert up.urljoin('http://a/b/c/d;p?q', '../../') == 'http://a/'
    assert up.urljoin('http://a/b/c/d;p?q', '../../g') == 'http://a/g'
    assert up.urljoin('http://a/b/c/d;p?q', '../../../g') == 'http://a/g'
    assert up.urljoin('http://a/b/c/d;p?q', '../../../../g') == 'http://a/g'
    assert up.urljoin('http://a/b/c/d;p?q', '/./g') == 'http://a/g'
    assert up.urljoin('http://a/b/c/d;p?q', '/../g') == 'http://a/g'
    assert up.urljoin('http://a/b/c/d;p?q', 'g.') == 'http://a/b/c/g.'
    assert up.urljoin('http://a/b/c/d;p?q', '.g') == 'http://a/b/c/.g'
    assert up.urljoin('http://a/b/c/d;p?q', 'g..') == 'http://a/b/c/g..'
    assert up.urljoin('http://a/b/c/d;p?q', '..g') == 'http://a/b/c/..g'
    assert up.urljoin('http://a/b/c/d;p?q', './../g') == 'http://a/b/g'
    assert up.urljoin('http://a/b/c/d;p?q', './g/.') == 'http://a/b/c/g/'
    assert up.urljoin('http://a/b/c/d;p?q', 'g/./h') == 'http://a/b/c/g/h'
    assert up.urljoin('http://a/b/c/d;p?q', 'g/../h') == 'http://a/b/c/h'
    assert up.urljoin('http://a/b/c/d;p?q', 'g;x=1/./y') == 'http://a/b/c/g;x=1/y'
    assert up.urljoin('http://a/b/c/d;p?q', 'g;x=1/../y') == 'http://a/b/c/y'
    assert up.urljoin('http://a/b/c/d;p?q', 'http:g') == 'http://a/b/c/g'
    assert up.urljoin('http://a/b/c/d;p?q', 'http://other/x') == 'http://other/x'
    assert up.urljoin('http://a/b/c/d;p?q', 'https://a/b') == 'https://a/b'
    assert up.urljoin('http://a/b/c/d;p?q', 'mailto:x@y') == 'mailto:x@y'
    assert up.urljoin('http://a/b/c/d;p?q', 'g?y/./x') == 'http://a/b/c/g?y/./x'
    assert up.urljoin('http://a/b/c/d;p?q', 'g#s/./x') == 'http://a/b/c/g#s/./x'
    assert up.urljoin('http://a/b/c/d;p?q', '../../../../..') == 'http://a/'
    assert up.urljoin('', 'x') == 'x'
    assert up.urljoin('http://h', 'p') == 'http://h/p'
    assert up.urljoin('http://h/', 'p') == 'http://h/p'
    assert up.urljoin('http://h/a', 'b') == 'http://h/b'
    assert up.urljoin('file:///a/b', 'c') == 'file:///a/c'
    assert up.urljoin('http://h/a/b/', '../../../x') == 'http://h/x'
    assert up.urljoin('a/b', 'c') == 'a/c'
    assert up.urljoin('/a/b', 'c') == '/a/c'
    assert up.urljoin('//h/a', 'b') == '//h/b'
    d = up.urldefrag('http://h/p?q#frag')
    assert (d.url, d.fragment) == ('http://h/p?q', 'frag')
    d2 = up.urldefrag('http://h/p')
    assert (d2.url, d2.fragment) == ('http://h/p', '')
    assert d.geturl() == 'http://h/p?q#frag'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_quote_and_unquote, test_quote_and_unquote.__name__)
    registry.add_test_method(test_query_strings, test_query_strings.__name__)
    registry.add_test_method(test_urlsplit_and_urlparse, test_urlsplit_and_urlparse.__name__)
    registry.add_test_method(test_urljoin, test_urljoin.__name__)
