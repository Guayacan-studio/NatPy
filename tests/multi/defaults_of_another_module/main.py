import lib
import shapes
from shapes import Shape


def __main__() -> int:
    print(lib.apply(), lib.apply(n=10))
    print(lib.lam(n=5), lib.lam())
    print(lib.tree(), lib.tree(d=9))
    print(lib.attrs(), lib.attrs(l=lib.Level.LOW))
    print(lib.far(), lib.far(w=1))
    print(lib.boxed(), lib.boxed(r=None))
    print(lib.kw(), lib.kw(a=1))
    print(lib.Widget(z=2).go(g=lib.double), lib.Widget().go())
    print(shapes.total([Shape()]), Shape().color.name)
    return 0
