# Entry module: mixes two unrelated `Token` types in one signature — one by
# qualified name, one via `from ... import ... as`. Based on the worked example
# in modules.md §1.
from __future__ import annotations
import core_math
from auth import Token as AuthToken

def authorize(math_token: core_math.Token, user_token: AuthToken) -> bool:
    return math_token.id == user_token.id

mt: core_math.Token = core_math.Token(7)

ut: AuthToken = AuthToken(7)

def __main__() -> int:
    assert authorize(mt, ut)
    return 0
