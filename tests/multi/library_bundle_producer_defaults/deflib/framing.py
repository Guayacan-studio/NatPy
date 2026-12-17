from __future__ import annotations


def header(magic: bytes = b"NP\x00", width: int = 2, pad: bytes = b".") -> bytes:
    return magic * width + pad


def label(text: str = "n", count: int = 1) -> str:
    return text * count


class Frame:
    tag: bytes
    body: bytes

    def __init__(self, tag: bytes = b"\x01", body: bytes = b"ab") -> None:
        self.tag = tag
        self.body = body

    def render(self, sep: bytes = b"|", repeat: int = 1) -> bytes:
        return (self.tag + sep + self.body) * repeat


def mix(a: int, b: int = -3, c: str = "x", d: list[int] = [1, 2], e: float = 2.5, f: bytes = b"\x00z") -> str:
    return f"{a} {b} {c} {d} {e} {len(f)}"


type Pair[T] = tuple[T, T]


def swap(p: Pair[int]) -> Pair[int]:
    return (p[1], p[0])
