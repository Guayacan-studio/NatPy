# natpy-test: kind=native-only expect=run
# summary: os.path and pathlib on Windows paths -- drives, UNC shares, backslash input, roots -- against what ntpath /
#   PureWindowsPath compute, spelled with "/" (NatPy's one separator); a no-op on other platforms
# exercises: runtime/python/natpy_stdlib/os/path.py, runtime/python/natpy_stdlib/pathlib.py
#
# The expected values are ntpath's / PureWindowsPath's results with "\\" turned into "/" (isabs follows ntpath too),
# computed by CPython 3.14. Native-only because CPython on Windows returns backslashes.

from __future__ import annotations
import os
import os.path
import platform
from pathlib import Path


def test_splitting_and_normalization() -> None:
    assert os.path.splitdrive('C:\\Users\\user\\file.txt') == ('C:', '/Users/user/file.txt')
    assert os.path.splitroot('C:\\Users\\user\\file.txt') == ('C:', '/', 'Users/user/file.txt')
    assert os.path.split('C:\\Users\\user\\file.txt') == ('C:/Users/user', 'file.txt')
    assert os.path.basename('C:\\Users\\user\\file.txt') == 'file.txt'
    assert os.path.dirname('C:\\Users\\user\\file.txt') == 'C:/Users/user'
    assert os.path.normpath('C:\\Users\\user\\file.txt') == 'C:/Users/user/file.txt'
    assert os.path.isabs('C:\\Users\\user\\file.txt') == True
    assert os.path.normcase('C:\\Users\\user\\file.txt') == 'c:/users/user/file.txt'
    assert os.path.splitdrive('C:/Users/user/file.txt') == ('C:', '/Users/user/file.txt')
    assert os.path.splitroot('C:/Users/user/file.txt') == ('C:', '/', 'Users/user/file.txt')
    assert os.path.split('C:/Users/user/file.txt') == ('C:/Users/user', 'file.txt')
    assert os.path.basename('C:/Users/user/file.txt') == 'file.txt'
    assert os.path.dirname('C:/Users/user/file.txt') == 'C:/Users/user'
    assert os.path.normpath('C:/Users/user/file.txt') == 'C:/Users/user/file.txt'
    assert os.path.isabs('C:/Users/user/file.txt') == True
    assert os.path.normcase('C:/Users/user/file.txt') == 'c:/users/user/file.txt'
    assert os.path.splitdrive('C:\\') == ('C:', '/')
    assert os.path.splitroot('C:\\') == ('C:', '/', '')
    assert os.path.split('C:\\') == ('C:/', '')
    assert os.path.basename('C:\\') == ''
    assert os.path.dirname('C:\\') == 'C:/'
    assert os.path.normpath('C:\\') == 'C:/'
    assert os.path.isabs('C:\\') == True
    assert os.path.normcase('C:\\') == 'c:/'
    assert os.path.splitdrive('C:/') == ('C:', '/')
    assert os.path.splitroot('C:/') == ('C:', '/', '')
    assert os.path.split('C:/') == ('C:/', '')
    assert os.path.basename('C:/') == ''
    assert os.path.dirname('C:/') == 'C:/'
    assert os.path.normpath('C:/') == 'C:/'
    assert os.path.isabs('C:/') == True
    assert os.path.normcase('C:/') == 'c:/'
    assert os.path.splitdrive('C:') == ('C:', '')
    assert os.path.splitroot('C:') == ('C:', '', '')
    assert os.path.split('C:') == ('C:', '')
    assert os.path.basename('C:') == ''
    assert os.path.dirname('C:') == 'C:'
    assert os.path.normpath('C:') == 'C:'
    assert os.path.isabs('C:') == False
    assert os.path.normcase('C:') == 'c:'
    assert os.path.splitdrive('C:rel\\x') == ('C:', 'rel/x')
    assert os.path.splitroot('C:rel\\x') == ('C:', '', 'rel/x')
    assert os.path.split('C:rel\\x') == ('C:rel', 'x')
    assert os.path.basename('C:rel\\x') == 'x'
    assert os.path.dirname('C:rel\\x') == 'C:rel'
    assert os.path.normpath('C:rel\\x') == 'C:rel/x'
    assert os.path.isabs('C:rel\\x') == False
    assert os.path.normcase('C:rel\\x') == 'c:rel/x'
    assert os.path.splitdrive('\\\\host\\share\\dir\\f.txt') == ('//host/share', '/dir/f.txt')
    assert os.path.splitroot('\\\\host\\share\\dir\\f.txt') == ('//host/share', '/', 'dir/f.txt')
    assert os.path.split('\\\\host\\share\\dir\\f.txt') == ('//host/share/dir', 'f.txt')
    assert os.path.basename('\\\\host\\share\\dir\\f.txt') == 'f.txt'
    assert os.path.dirname('\\\\host\\share\\dir\\f.txt') == '//host/share/dir'
    assert os.path.normpath('\\\\host\\share\\dir\\f.txt') == '//host/share/dir/f.txt'
    assert os.path.isabs('\\\\host\\share\\dir\\f.txt') == True
    assert os.path.normcase('\\\\host\\share\\dir\\f.txt') == '//host/share/dir/f.txt'
    assert os.path.splitdrive('//host/share/') == ('//host/share', '/')
    assert os.path.splitroot('//host/share/') == ('//host/share', '/', '')
    assert os.path.split('//host/share/') == ('//host/share/', '')
    assert os.path.basename('//host/share/') == ''
    assert os.path.dirname('//host/share/') == '//host/share/'
    assert os.path.normpath('//host/share/') == '//host/share/'
    assert os.path.isabs('//host/share/') == True
    assert os.path.normcase('//host/share/') == '//host/share/'
    assert os.path.splitdrive('//host/share') == ('//host/share', '')
    assert os.path.splitroot('//host/share') == ('//host/share', '', '')
    assert os.path.split('//host/share') == ('//host/share', '')
    assert os.path.basename('//host/share') == ''
    assert os.path.dirname('//host/share') == '//host/share'
    assert os.path.normpath('//host/share') == '//host/share'
    assert os.path.isabs('//host/share') == True
    assert os.path.normcase('//host/share') == '//host/share'
    assert os.path.splitdrive('/rooted/path') == ('', '/rooted/path')
    assert os.path.splitroot('/rooted/path') == ('', '/', 'rooted/path')
    assert os.path.split('/rooted/path') == ('/rooted', 'path')
    assert os.path.basename('/rooted/path') == 'path'
    assert os.path.dirname('/rooted/path') == '/rooted'
    assert os.path.normpath('/rooted/path') == '/rooted/path'
    assert os.path.isabs('/rooted/path') == False
    assert os.path.normcase('/rooted/path') == '/rooted/path'
    assert os.path.splitdrive('\\rooted') == ('', '/rooted')
    assert os.path.splitroot('\\rooted') == ('', '/', 'rooted')
    assert os.path.split('\\rooted') == ('/', 'rooted')
    assert os.path.basename('\\rooted') == 'rooted'
    assert os.path.dirname('\\rooted') == '/'
    assert os.path.normpath('\\rooted') == '/rooted'
    assert os.path.isabs('\\rooted') == False
    assert os.path.normcase('\\rooted') == '/rooted'
    assert os.path.splitdrive('relative\\sub\\file.tar.gz') == ('', 'relative/sub/file.tar.gz')
    assert os.path.splitroot('relative\\sub\\file.tar.gz') == ('', '', 'relative/sub/file.tar.gz')
    assert os.path.split('relative\\sub\\file.tar.gz') == ('relative/sub', 'file.tar.gz')
    assert os.path.basename('relative\\sub\\file.tar.gz') == 'file.tar.gz'
    assert os.path.dirname('relative\\sub\\file.tar.gz') == 'relative/sub'
    assert os.path.normpath('relative\\sub\\file.tar.gz') == 'relative/sub/file.tar.gz'
    assert os.path.isabs('relative\\sub\\file.tar.gz') == False
    assert os.path.normcase('relative\\sub\\file.tar.gz') == 'relative/sub/file.tar.gz'
    assert os.path.splitdrive('rel/./a/../b') == ('', 'rel/./a/../b')
    assert os.path.splitroot('rel/./a/../b') == ('', '', 'rel/./a/../b')
    assert os.path.split('rel/./a/../b') == ('rel/./a/..', 'b')
    assert os.path.basename('rel/./a/../b') == 'b'
    assert os.path.dirname('rel/./a/../b') == 'rel/./a/..'
    assert os.path.normpath('rel/./a/../b') == 'rel/b'
    assert os.path.isabs('rel/./a/../b') == False
    assert os.path.normcase('rel/./a/../b') == 'rel/./a/../b'
    assert os.path.splitdrive('a//b///c') == ('', 'a//b///c')
    assert os.path.splitroot('a//b///c') == ('', '', 'a//b///c')
    assert os.path.split('a//b///c') == ('a//b', 'c')
    assert os.path.basename('a//b///c') == 'c'
    assert os.path.dirname('a//b///c') == 'a//b'
    assert os.path.normpath('a//b///c') == 'a/b/c'
    assert os.path.isabs('a//b///c') == False
    assert os.path.normcase('a//b///c') == 'a//b///c'
    assert os.path.splitdrive('D:\\a\\..\\..\\b') == ('D:', '/a/../../b')
    assert os.path.splitroot('D:\\a\\..\\..\\b') == ('D:', '/', 'a/../../b')
    assert os.path.split('D:\\a\\..\\..\\b') == ('D:/a/../..', 'b')
    assert os.path.basename('D:\\a\\..\\..\\b') == 'b'
    assert os.path.dirname('D:\\a\\..\\..\\b') == 'D:/a/../..'
    assert os.path.normpath('D:\\a\\..\\..\\b') == 'D:/b'
    assert os.path.isabs('D:\\a\\..\\..\\b') == True
    assert os.path.normcase('D:\\a\\..\\..\\b') == 'd:/a/../../b'
    assert os.path.splitdrive('c:\\Mixed\\CASE') == ('c:', '/Mixed/CASE')
    assert os.path.splitroot('c:\\Mixed\\CASE') == ('c:', '/', 'Mixed/CASE')
    assert os.path.split('c:\\Mixed\\CASE') == ('c:/Mixed', 'CASE')
    assert os.path.basename('c:\\Mixed\\CASE') == 'CASE'
    assert os.path.dirname('c:\\Mixed\\CASE') == 'c:/Mixed'
    assert os.path.normpath('c:\\Mixed\\CASE') == 'c:/Mixed/CASE'
    assert os.path.isabs('c:\\Mixed\\CASE') == True
    assert os.path.normcase('c:\\Mixed\\CASE') == 'c:/mixed/case'
    assert os.path.splitdrive('') == ('', '')
    assert os.path.splitroot('') == ('', '', '')
    assert os.path.split('') == ('', '')
    assert os.path.basename('') == ''
    assert os.path.dirname('') == ''
    assert os.path.normpath('') == '.'
    assert os.path.isabs('') == False
    assert os.path.normcase('') == ''
    assert os.path.splitdrive('.') == ('', '.')
    assert os.path.splitroot('.') == ('', '', '.')
    assert os.path.split('.') == ('', '.')
    assert os.path.basename('.') == '.'
    assert os.path.dirname('.') == ''
    assert os.path.normpath('.') == '.'
    assert os.path.isabs('.') == False
    assert os.path.normcase('.') == '.'
    assert os.path.splitdrive('..\\up') == ('', '../up')
    assert os.path.splitroot('..\\up') == ('', '', '../up')
    assert os.path.split('..\\up') == ('..', 'up')
    assert os.path.basename('..\\up') == 'up'
    assert os.path.dirname('..\\up') == '..'
    assert os.path.normpath('..\\up') == '../up'
    assert os.path.isabs('..\\up') == False
    assert os.path.normcase('..\\up') == '../up'
    assert os.path.splitdrive('C:\\a\\b\\') == ('C:', '/a/b/')
    assert os.path.splitroot('C:\\a\\b\\') == ('C:', '/', 'a/b/')
    assert os.path.split('C:\\a\\b\\') == ('C:/a/b', '')
    assert os.path.basename('C:\\a\\b\\') == ''
    assert os.path.dirname('C:\\a\\b\\') == 'C:/a/b'
    assert os.path.normpath('C:\\a\\b\\') == 'C:/a/b'
    assert os.path.isabs('C:\\a\\b\\') == True
    assert os.path.normcase('C:\\a\\b\\') == 'c:/a/b/'
    assert os.path.splitdrive('x') == ('', 'x')
    assert os.path.splitroot('x') == ('', '', 'x')
    assert os.path.split('x') == ('', 'x')
    assert os.path.basename('x') == 'x'
    assert os.path.dirname('x') == ''
    assert os.path.normpath('x') == 'x'
    assert os.path.isabs('x') == False
    assert os.path.normcase('x') == 'x'
    assert os.path.splitdrive('C:\\a\\.\\b\\..\\c') == ('C:', '/a/./b/../c')
    assert os.path.splitroot('C:\\a\\.\\b\\..\\c') == ('C:', '/', 'a/./b/../c')
    assert os.path.split('C:\\a\\.\\b\\..\\c') == ('C:/a/./b/..', 'c')
    assert os.path.basename('C:\\a\\.\\b\\..\\c') == 'c'
    assert os.path.dirname('C:\\a\\.\\b\\..\\c') == 'C:/a/./b/..'
    assert os.path.normpath('C:\\a\\.\\b\\..\\c') == 'C:/a/c'
    assert os.path.isabs('C:\\a\\.\\b\\..\\c') == True
    assert os.path.normcase('C:\\a\\.\\b\\..\\c') == 'c:/a/./b/../c'


def test_join() -> None:
    assert os.path.join('C:\\a', 'b') == 'C:/a/b'
    assert os.path.join('C:\\a', 'b', 'c.txt') == 'C:/a/b/c.txt'
    assert os.path.join('C:\\a\\', 'b') == 'C:/a/b'
    assert os.path.join('C:\\a', '\\b') == 'C:/b'
    assert os.path.join('C:\\a', 'D:\\b') == 'D:/b'
    assert os.path.join('C:\\a', 'D:b') == 'D:b'
    assert os.path.join('C:', 'b') == 'C:b'
    assert os.path.join('C:', '\\b') == 'C:/b'
    assert os.path.join('a', 'b') == 'a/b'
    assert os.path.join('a', '') == 'a/'
    assert os.path.join('', 'b') == 'b'
    assert os.path.join('a', 'C:\\b') == 'C:/b'
    assert os.path.join('//host/share', 'x') == '//host/share/x'
    assert os.path.join('//host/share/', 'x') == '//host/share/x'
    assert os.path.join('//host/share', '\\x') == '//host/share/x'
    assert os.path.join('c:\\a', 'C:b') == 'C:/a/b'
    assert os.path.join('a/b', '../c') == 'a/b/../c'
    assert os.path.join('C:\\a', '..', 'b') == 'C:/a/../b'
    assert os.path.join('x') == 'x'


def test_pathlib_on_windows_paths() -> None:
    p = Path('C:\\Users\\user\\file.tar.gz')
    assert p.name == 'file.tar.gz' and p.suffix == '.gz' and p.stem == 'file.tar'
    assert str(p.parent) == 'C:/Users/user'
    assert p.anchor == 'C:/' and p.is_absolute() == True
    assert p.parts == ['C:/', 'Users', 'user', 'file.tar.gz']
    p = Path('C:/Users/user/')
    assert p.name == 'user' and p.suffix == '' and p.stem == 'user'
    assert str(p.parent) == 'C:/Users'
    assert p.anchor == 'C:/' and p.is_absolute() == True
    assert p.parts == ['C:/', 'Users', 'user']
    p = Path('C:\\')
    assert p.name == '' and p.suffix == '' and p.stem == ''
    assert str(p.parent) == 'C:/'
    assert p.anchor == 'C:/' and p.is_absolute() == True
    assert p.parts == ['C:/']
    p = Path('C:')
    assert p.name == '' and p.suffix == '' and p.stem == ''
    assert str(p.parent) == 'C:'
    assert p.anchor == 'C:' and p.is_absolute() == False
    assert p.parts == ['C:']
    p = Path('\\\\host\\share\\dir\\f.txt')
    assert p.name == 'f.txt' and p.suffix == '.txt' and p.stem == 'f'
    assert str(p.parent) == '//host/share/dir'
    assert p.anchor == '//host/share/' and p.is_absolute() == True
    assert p.parts == ['//host/share/', 'dir', 'f.txt']
    p = Path('relative\\sub\\file')
    assert p.name == 'file' and p.suffix == '' and p.stem == 'file'
    assert str(p.parent) == 'relative/sub'
    assert p.anchor == '' and p.is_absolute() == False
    assert p.parts == ['relative', 'sub', 'file']
    p = Path('\\rooted\\x')
    assert p.name == 'x' and p.suffix == '' and p.stem == 'x'
    assert str(p.parent) == '/rooted'
    assert p.anchor == '/' and p.is_absolute() == False
    assert p.parts == ['/', 'rooted', 'x']
    p = Path('C:\\a\\..\\b')
    assert p.name == 'b' and p.suffix == '' and p.stem == 'b'
    assert str(p.parent) == 'C:/a/..'
    assert p.anchor == 'C:/' and p.is_absolute() == True
    assert p.parts == ['C:/', 'a', '..', 'b']
    assert str(Path('C:\\a') / 'b' / 'c.txt') == 'C:/a/b/c.txt'
    assert str(Path('C:/a') / 'D:/b') == 'D:/b'
    assert str(Path('a') / 'b') == 'a/b'
    assert Path('C:\\a\\b') == Path('C:/a/b')
    assert str(Path('C:/a/b/c').with_name('z.txt')) == 'C:/a/b/z.txt'
    assert str(Path('C:/a/b.txt').with_suffix('.md')) == 'C:/a/b.md'
    assert [str(x) for x in Path('C:/a/b/c').parents] == ['C:/a/b', 'C:/a', 'C:/']
    assert str(Path('C:/a/b/c').relative_to(Path('C:/a'))) == 'b/c'


def __main__() -> int:
    if platform.system() != "Windows":
        return 0
    test_splitting_and_normalization()
    test_join()
    test_pathlib_on_windows_paths()
    cwd = Path.cwd()
    assert cwd.is_absolute() and "\\" not in str(cwd)
    assert cwd.parent != cwd or str(cwd) == str(cwd.anchor)
    assert os.path.isabs(os.path.abspath("somewhere/relative"))
    # the drive (C: or //host/share when the working directory is on a network share) is kept for a rooted path
    assert os.path.abspath("/rooted") == os.path.splitdrive(str(cwd))[0] + "/rooted"
    return 0
