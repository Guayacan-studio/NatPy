# natpy-test: kind=native-only expect=run
# summary: json's encoder and decoder classes, which NatPy takes as `encoder_cls` and `decoder_cls`
# exercises: runtime/python/natpy_stdlib/json.py

from __future__ import annotations
import json


class _Point:
    x: int = 4


class _Encoder(json.JSONEncoder):
    def default(self, o: object) -> object:
        if isinstance(o, _Point):
            return {"x": o.x}
        return super().default(o)


class _Upper(json.JSONDecoder):
    def decode(self, s: str) -> object | None:
        return super().decode(s.upper())


def _refusal(o: object) -> str:
    try:
        json.dumps(o, encoder_cls=_Encoder)
    except TypeError as e:
        return str(e)
    return ""


def __main__() -> int:
    items: list[object | None] = [_Point(), 1]
    assert json.dumps(items, encoder_cls=_Encoder) == '[{"x": 4}, 1]'
    assert _refusal(_Encoder()) == "Object of type _Encoder is not JSON serializable"
    assert json.JSONEncoder().encode(items[1:]) == "[1]"
    assert repr(json.loads('["a"]', decoder_cls=_Upper)) == "['A']"
    return 0
