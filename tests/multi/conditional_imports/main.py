# Entry module of `conditional_imports`: `if`/`elif`/`else` import blocks whose conditions read
# imported Final constants (modules.md §9). Untaken arms may name modules that do not exist.
from config import FEATURE, LEVEL, DEBUG, NEG
from settings import LEVEL as SLEVEL
import settings as s
import config

if FEATURE:
    from feature.nice import Factory as FeatFact
    from feature.util import UtilClass
else:
    from stub import StubMock as FeatFact
    from stub import UtilClass

if DEBUG or LEVEL > 5:
    from missing_module import describe
elif 0 < SLEVEL <= 2 and not DEBUG:
    if s.MODE == 1 and NEG < 0:
        from level2 import describe
    else:
        from missing_module_two import describe
else:
    from level1 import describe

if config.NEG == -3 and True:
    import level1 as lv
else:
    import level2 as lv


def __main__() -> int:
    f = FeatFact()
    assert f.name() == "nice"
    assert UtilClass().kind() == "real"
    assert describe() == "two"
    assert lv.describe() == "one"
    print(f.name(), UtilClass().kind(), describe(), lv.describe())
    return 0
