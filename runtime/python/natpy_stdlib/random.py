# Portions derived from CPython 3.14 (Lib/random.py), Copyright (c) 2001 Python Software Foundation;
# All Rights Reserved. Used under the PSF License Agreement Version 2: see NOTICE.
"""random -- a seedable ``Random`` class, plus module-level convenience
wrappers delegating to one hidden global instance.

NatPy's ``random`` module (scope-triage.md). Covers both the module-level
convenience functions over a shared global RNG core and a real,
independently-instantiable ``Random`` class, **bit-compatible with real
CPython** (3.14) for any seed that fits in NatPy's 64-bit ``int`` -- see
``<natpy_rt/random.h>``'s top-of-file comment for the generator core, and
the per-method notes below for the algorithm layer.

Architecture mirrors CPython's own ``Lib/random.py`` exactly: every
module-level convenience function is a thin delegation to a bound method
of one hidden global ``Random`` instance (`_global_instance()`, a lazily-
constructed function-local static -- see its own docstring for why this is
a singleton *function*, not a namespace-scope module variable) -- not a
second implementation. ``Random`` itself owns a private per-instance engine
(`<natpy_rt/random.h>`'s layer-2 ``natpy_rt_random_instance_*`` free
functions operating on the class-body raw field ``this->_engine``, the same
raw-field pattern ``uuid.py``'s ``UUID``/``builtins.py``'s ``bytearray``
use), so two ``Random()`` instances -- or the same instance reseeded --
produce independent streams. ``uuid.py``'s ``uuid4()`` is untouched: it
still calls layer-1's global ``natpy_rt_random_u64()`` directly, not
anything on ``Random`` or its per-instance engine.

**Bit-compatibility, method by method** (against CPython 3.14's
``Lib/random.py``; ``tests/cases/random_wave1.py`` pins each against
CPython-generated vectors):

- ``seed(a)``: for a non-``None`` `int` `a`, reseeds via
  `<natpy_rt/random.h>`'s `mt19937_seed_int64`, CPython's real
  `init_by_array`-based integer seeding restricted to the `int64_t` domain
  (see that header's feasibility note) -- bit-exact for every representable
  seed, a negative one seeding as its magnitude. `a is None` reseeds
  nondeterministically (`std::random_device`); no seed value exists to
  compare there, so that path is (and can only ever be) invariant-tested.
  CPython's other seed types (`float`, `str`, `bytes`) are not accepted:
  `str`/`bytes` seeding goes through SHA-512 of the text and `float` through
  its hash, neither of which NatPy has.
- ``getstate()`` / ``setstate(state)``: CPython's exact state tuple,
  ``(3, (624 Mersenne-Twister words..., index), gauss_next)``, typed
  ``tuple[int, tuple[int, ...], float | None]``. A state taken from
  CPython's ``random.getstate()`` (the words, the index, the cached
  ``gauss_next``) restores here and continues the identical stream, and the
  other way around. ``setstate`` validates like CPython (`ValueError` for a
  wrong-size vector, an index outside ``[0, 624]`` or a version other than
  2 or 3; `OverflowError` for a negative word); a version-2 state is
  reduced modulo 2**32 per word as CPython does.
- ``random()``: `<natpy_rt/random.h>`'s `mt19937_random_double`, CPython's
  exact `(genrand_uint32()>>5)*2**26 + (genrand_uint32()>>6)` 53-bit
  construction. Bit-exact.
- ``getrandbits(k)``: `k` in `[0, 63]` uses CPython's exact word-packing
  algorithm (`<natpy_rt/random.h>`'s `mt19937_getrandbits`). Bit-exact there.
  `k` above 63 is a `ValueError` where CPython returns an arbitrary-precision
  result: NatPy's `int` is a signed 64-bit integer, so a 64-bit draw could set
  the sign bit and a wider one has no representation. A caller that needs
  more bits composes them from draws that fit (`getrandbits(32)` is exactly
  one Mersenne-Twister output word, so ``(getrandbits(32) << 32) |
  getrandbits(32)`` equals CPython's `getrandbits(64)` as an unsigned
  value) or uses ``randbytes``.
- ``_randbelow(n)``: CPython's real `_randbelow_with_getrandbits` --
  `k = n.bit_length(); r = getrandbits(k); while r >= n: r = getrandbits(k)`
  -- reproduced exactly below. Every caller below (`randrange`/`randint`/
  `choice`/`shuffle`/`sample`) goes through this, in CPython's exact call
  order, so the *sequence* of `getrandbits` draws matches CPython's.
- ``randrange``/``randint``: CPython's exact width/step arithmetic,
  including the non-unit-step floor-division formulas. Bit-exact.
- ``choice``: `seq[self._randbelow(len(seq))]`. Bit-exact.
- ``shuffle``: CPython's exact reversed-range Fisher-Yates. Bit-exact.
- ``sample``: CPython's real *dual*-algorithm `sample` (the pool-list path
  for small populations, the rejection-`set` path for large ones, with the
  exact `setsize` threshold), so the sequence and count of `_randbelow`
  calls match. `counts=` is not implemented.
- ``choices``: CPython's signature ``choices(population, weights=None,
  cum_weights=None, k=1)`` and its two paths -- unweighted
  `population[floor(random() * n)]` per pick, or a cumulative-weight +
  `bisect` selection (``hi = n - 1``). Bit-exact. `cum_weights` and `k` are
  positional-or-keyword here (CPython's are keyword-only: a generic method
  with defaulted parameters followed by a keyword-only bundle does not
  compile today); every call CPython accepts is accepted. `weights`/`cum_weights` are
  `Sequence[float]` (a `list[int]` of weights is not a `Sequence[float]`:
  spell them `1.0, 2.0, ...`).
- ``gauss``: CPython's exact cached-second-value Box-Muller variant.
  Bit-exact, including the every-other-call caching.
- ``randbytes(n)``: CPython's `getrandbits(n * 8).to_bytes(n, 'little')`,
  built from the same 32-bit words in the same order (the last, partial
  word is the top bits of one more output), bit-exact for every `n`.
- ``triangular``, ``expovariate``, ``normalvariate``, ``lognormvariate``,
  ``paretovariate``, ``weibullvariate``: CPython's formulas over the same
  `random()` draws. The draws are bit-exact; the results go through the C
  library's `log`/`exp`/`sqrt`/`pow`, so they agree with CPython wherever
  the platform's libm does (always for `sqrt`, to the last digit in
  practice for the rest). `gammavariate`, `betavariate`, `vonmisesvariate` and
  `binomialvariate` are not provided.

**Scope decisions, deviations from CPython:**

- ``randrange(start, stop=None, step=1)``: NatPy's default-arg machinery is
  plain positional defaults -- one method with an explicit `stop is None`
  dispatch, same arithmetic either way.
- ``seed(a, version=2)``: no `version` parameter.
- ``getrandbits(k)``: no arbitrary-precision `k` (see above).
- No ``SystemRandom``, ``__reduce__``/pickling of a ``Random``, or
  ``random.main()``.
"""
from __future__ import annotations

from typing import Final, Sequence
import math

from natpy import __cpp_include__, __emit_cpp__


__cpp_include__("<natpy_rt/random.h>", cpp_only=False)


# 4 * exp(-0.5) / sqrt(2.0), the Kinderman-Monahan constant `normalvariate` uses.
_NV_MAGICCONST: Final[float] = 4.0 * 0.6065306597126334 / 1.4142135623730951


class Random:
    """An independently-seedable pseudo-random number generator.

    Each instance owns a private `NatPy::rt::MT19937State` engine
    (`this->_engine`, a raw class-body field -- see this module's
    docstring), a bit-for-bit port of CPython's own Mersenne Twister core
    (`<natpy_rt/random.h>`). Unseeded construction draws entropy from
    `std::random_device`; two unseeded instances are independent with
    overwhelming probability, and two instances seeded with the same `int`
    produce identical, CPython-matching subsequent streams.
    """

    __emit_cpp__("""
    protected: NatPy::rt::MT19937State _engine;

    public:
    """)

    VERSION: Final[int] = 3

    gauss_next: float | None

    def __init__(self, seed: int | None = None) -> None:
        self.gauss_next = None
        self.seed(seed)

    def seed(self, a: int | None = None) -> None:
        """Reseed this instance. `None` (the default) reseeds
        nondeterministically from `std::random_device`; an explicit `int`
        reseeds deterministically via CPython's real `init_by_array`
        algorithm -- two instances (here or in real CPython) seeded with
        the same `int` value produce identical subsequent streams.
        """
        if a is None:
            __emit_cpp__("NatPy::rt::natpy_rt_random_instance_seed_random(this->_engine);")
            self.gauss_next = None
            return

        real_seed: int = a
        __emit_cpp__("NatPy::rt::natpy_rt_random_instance_seed(this->_engine, real_seed);")
        self.gauss_next = None

    def getstate(self) -> tuple[int, tuple[int, ...], float | None]:
        """Return the generator's state, CPython's `(3, (w0, ..., w623,
        index), gauss_next)`: the 624 Mersenne-Twister words, the index into
        them, and the cached second Box-Muller deviate (or `None`)."""
        words: list[int] = []
        __emit_cpp__("""
        for (int j = 0; j < NatPy::rt::MT19937State::kN; ++j) {
            words->append(static_cast<int64_t>(this->_engine.mt[j]));
        }
        words->append(static_cast<int64_t>(this->_engine.index));
        """)
        return (Random.VERSION, tuple(words), self.gauss_next)

    def setstate(self, state: tuple[int, tuple[int, ...], float | None]) -> None:
        """Restore a state returned by `getstate()` (or CPython's
        `random.getstate()`). Raises `ValueError` for an unknown version, a
        vector that is not 625 long or an index outside `[0, 624]`."""
        version: int = state[0]
        internal: tuple[int, ...] = state[1]
        if version != 3 and version != 2:
            raise ValueError(
                "state with version " + str(version) + " passed to Random.setstate() of version 3."
            )
        if len(internal) != 625:
            raise ValueError("state vector is the wrong size")
        words: list[int] = []
        i: int = 0
        while i < 624:
            word: int = internal[i]
            if version == 2:
                word = word % 4294967296
            elif word < 0:
                raise OverflowError("can't convert negative value to unsigned int")
            words.append(word & 4294967295)
            i += 1
        index: int = internal[624]
        if index < 0 or index > 624:
            raise ValueError("invalid state")
        self.gauss_next = state[2]
        __emit_cpp__("""
        for (int j = 0; j < NatPy::rt::MT19937State::kN; ++j) {
            this->_engine.mt[j] = static_cast<uint32_t>(words->getitem(j));
        }
        this->_engine.index = static_cast<int>(index);
        """)

    def _bit_length(self, n: int) -> int:
        """`n.bit_length()` for non-negative `n` -- the only shape
        `_randbelow` ever needs it in. Plain NatPy loop; no RT primitive
        needed.
        """
        bits: int = 0
        v: int = n
        while v > 0:
            bits += 1
            v = v >> 1
        return bits

    def _randbelow(self, n: int) -> int:
        """Return a random int in `[0, n)`. Defined for `n > 0`. CPython's
        real `_randbelow_with_getrandbits` verbatim: draw `k =
        n.bit_length()` random bits and reject until the draw is `< n`.
        Every higher-level integer/sequence method below funnels through
        this, in the same call order CPython's own methods use, so the
        exact *sequence* of draws matches, not just each individual one.
        """
        k: int = self._bit_length(n)
        r: int = self.getrandbits(k)
        while r >= n:
            r = self.getrandbits(k)
        return r

    def random(self) -> float:
        """Return the next random floating point number in [0.0, 1.0)."""
        return __emit_cpp__[float]("NatPy::rt::natpy_rt_random_instance_double(this->_engine)")

    def randint(self, a: int, b: int) -> int:
        """Return a random integer N such that a <= N <= b."""
        if b < a:
            raise ValueError("empty range in randrange(" + str(a) + ", " + str(b + 1) + ")")
        return a + self._randbelow(b - a + 1)

    def randrange(self, start: int, stop: int | None = None, step: int = 1) -> int:
        """`randrange(stop)` returns from `[0, stop)`; `randrange(start,
        stop[, step])` returns from `[start, stop)` stepped by `step`.
        CPython's exact width/step arithmetic (`Lib/random.py`'s real
        `randrange`), including the non-unit-step floor-division formulas.
        """
        istart: int = start
        if stop is None:
            if istart > 0:
                return self._randbelow(istart)
            raise ValueError("empty range for randrange()")

        istop: int = stop
        width: int = istop - istart
        istep: int = step
        if istep == 1:
            if width > 0:
                return istart + self._randbelow(width)
            raise ValueError("empty range in randrange(" + str(start) + ", " + str(istop) + ")")

        n: int = 0
        if istep > 0:
            n = (width + istep - 1) // istep
        elif istep < 0:
            n = (width + istep + 1) // istep
        else:
            raise ValueError("zero step for randrange()")
        if n <= 0:
            raise ValueError(
                "empty range in randrange(" + str(start) + ", " + str(istop) + ", " + str(istep) + ")"
            )
        return istart + istep * self._randbelow(n)

    def uniform(self, a: float, b: float) -> float:
        """Return a random floating point N such that a <= N <= b (or b <=
        N <= a if b < a). No validation of a <= b, matching CPython.
        """
        return __emit_cpp__[float]("a + (b - a) * NatPy::rt::natpy_rt_random_instance_double(this->_engine)")

    def triangular(self, low: float = 0.0, high: float = 1.0, mode: float | None = None) -> float:
        """Triangular distribution between *low* and *high* with the given
        *mode* (the midpoint when omitted)."""
        u: float = self.random()
        c: float = 0.5
        lo: float = low
        hi: float = high
        if mode is not None:
            if high == low:
                return low
            c = (mode - low) / (high - low)
        if u > c:
            u = 1.0 - u
            c = 1.0 - c
            lo = high
            hi = low
        return lo + (hi - lo) * math.sqrt(u * c)

    def normalvariate(self, mu: float = 0.0, sigma: float = 1.0) -> float:
        """Normal distribution (Kinderman and Monahan's ratio-of-uniforms
        method, as CPython's `normalvariate`)."""
        z: float = 0.0
        while True:
            u1: float = self.random()
            u2: float = 1.0 - self.random()
            z = _NV_MAGICCONST * (u1 - 0.5) / u2
            zz: float = z * z / 4.0
            if zz <= -math.log(u2):
                break
        return mu + z * sigma

    def lognormvariate(self, mu: float, sigma: float) -> float:
        """Log normal distribution: the exponential of a normal deviate."""
        return math.exp(self.normalvariate(mu, sigma))

    def expovariate(self, lambd: float = 1.0) -> float:
        """Exponential distribution with rate *lambd* (1 / the mean)."""
        return -math.log(1.0 - self.random()) / lambd

    def paretovariate(self, alpha: float) -> float:
        """Pareto distribution with shape *alpha*."""
        u: float = 1.0 - self.random()
        return math.pow(u, -1.0 / alpha)

    def weibullvariate(self, alpha: float, beta: float) -> float:
        """Weibull distribution with scale *alpha* and shape *beta*."""
        u: float = 1.0 - self.random()
        return alpha * math.pow(-math.log(u), 1.0 / beta)

    def choice[T](self, seq: Sequence[T]) -> T:
        """Return a random element from the non-empty sequence *seq*."""
        n: int = len(seq)
        if n == 0:
            raise IndexError("Cannot choose from an empty sequence")
        return seq[self._randbelow(n)]

    def _bisect_right(self, a: Sequence[float], x: float, hi: int) -> int:
        """`bisect.bisect_right(a, x, 0, hi)` -- NatPy has no `bisect` module,
        so `choices`'s weighted path gets its own plain binary search.
        """
        lo: int = 0
        top: int = hi
        while lo < top:
            mid: int = (lo + top) // 2
            if x < a[mid]:
                top = mid
            else:
                lo = mid + 1
        return lo

    def choices[T](
        self,
        population: Sequence[T],
        weights: Sequence[float] | None = None,
        cum_weights: Sequence[float] | None = None,
        k: int = 1,
    ) -> list[T]:
        """Return a `k`-length list of elements drawn **with** replacement
        from `population`: uniformly when neither `weights` nor
        `cum_weights` is given (`population[floor(random() * n)]` per
        pick), else by cumulative weight (a `bisect_right` over the running
        totals). CPython's exact algorithm and signature."""
        n: int = len(population)
        result: list[T] = list[T]()
        if cum_weights is None:
            if weights is None:
                nf: float = float(n)
                i: int = 0
                while i < k:
                    idx: int = math.floor(self.random() * nf)
                    result.append(population[idx])
                    i += 1
                return result
        elif weights is not None:
            raise TypeError("Cannot specify both weights and cumulative weights")
        cumulative: list[float] = []
        if cum_weights is not None:
            for c in cum_weights:
                cumulative.append(c)
        elif weights is not None:
            running: float = 0.0
            for w in weights:
                running += w
                cumulative.append(running)
        if len(cumulative) != n:
            raise ValueError("The number of weights does not match the population")
        total: float = cumulative[n - 1] + 0.0
        if total <= 0.0:
            raise ValueError("Total of weights must be greater than zero")
        if not math.isfinite(total):
            raise ValueError("Total of weights must be finite")
        hi: int = n - 1
        m: int = 0
        while m < k:
            idx2: int = self._bisect_right(cumulative, self.random() * total, hi)
            result.append(population[idx2])
            m += 1
        return result

    def shuffle[T](self, seq: list[T]) -> None:
        """Shuffle `seq` in place. CPython's exact reversed-range
        Fisher-Yates: `for i in reversed(range(1, len(x))): j =
        randbelow(i + 1); swap(x[i], x[j])`.
        """
        i: int = len(seq) - 1
        while i > 0:
            j: int = self._randbelow(i + 1)
            tmp: T = seq[i]
            seq[i] = seq[j]
            seq[j] = tmp
            i -= 1

    def sample[T](self, population: Sequence[T], k: int) -> list[T]:
        """Return a `k`-length list of elements chosen **without**
        replacement from `population`. Raises `ValueError` if `k` is
        negative or exceeds the population size (matches CPython).

        CPython's real `sample` picks between *two* algorithms depending on
        population size vs. `k` (`Lib/random.py`'s real `sample`, read in
        full): a shrinking-pool-list path when `n <= setsize` (small
        populations), or a growing-rejection-`set` path otherwise (large
        populations, where an `n`-length pool would be wasteful). CPython's
        exact `setsize` threshold (`21`, plus `4 ** ceil(log(k*3, 4))` once
        `k > 5`) is reproduced verbatim below so the *same* `(n, k)` picks
        the *same* algorithm as CPython, not just an algorithm that happens
        to also sample without replacement. `counts=` is not implemented
        (see this module's docstring).
        """
        n: int = len(population)
        if k < 0 or k > n:
            raise ValueError("Sample larger than population or is negative")
        result: list[T] = list[T]()
        setsize: int = 21
        if k > 5:
            setsize += 4 ** math.ceil(math.log(float(k * 3), 4.0))
        if n <= setsize:
            pool: list[T] = list[T]()
            p: int = 0
            while p < n:
                pool.append(population[p])
                p += 1
            i: int = 0
            while i < k:
                j: int = self._randbelow(n - i)
                result.append(pool[j])
                pool[j] = pool[n - i - 1]
                i += 1
        else:
            selected: set[int] = set()
            i2: int = 0
            while i2 < k:
                j2: int = self._randbelow(n)
                while j2 in selected:
                    j2 = self._randbelow(n)
                selected.add(j2)
                result.append(population[j2])
                i2 += 1
        return result

    def getrandbits(self, k: int) -> int:
        """Return a non-negative integer with `k` random bits, using
        CPython's exact little-endian word-packing algorithm. `k` must be
        in `[0, 63]` -- see this module's docstring for why 64 and above
        are excluded (NatPy `int` is a signed 64-bit `int64_t`).
        """
        if k < 0:
            raise ValueError("number of bits must be non-negative")
        if k > 63:
            raise ValueError(
                "getrandbits(" + str(k) + "): NatPy's int is a signed 64-bit integer, so k must be at most 63; "
                + "compose wider values from getrandbits(32) draws or use randbytes()"
            )
        return __emit_cpp__[int]("NatPy::rt::natpy_rt_random_instance_getrandbits(this->_engine, k)")

    def gauss(self, mu: float = 0.0, sigma: float = 1.0) -> float:
        """Return a random float from a normal (Gaussian) distribution
        with mean `mu` and standard deviation `sigma`. CPython's exact
        cached-second-value Box-Muller variant (`Lib/random.py`'s real
        `gauss`, not `normalvariate`'s Kinderman-Monahan method): every
        *other* call draws two fresh `random()` values and caches the
        second normal deviate in `self.gauss_next` for the following call,
        which returns it directly without drawing anything new.
        """
        z: float | None = self.gauss_next
        self.gauss_next = None
        if z is not None:
            return mu + z * sigma
        x2pi: float = self.random() * (2.0 * math.pi)
        g2rad: float = math.sqrt(-2.0 * math.log(1.0 - self.random()))
        result: float = math.cos(x2pi) * g2rad
        self.gauss_next = math.sin(x2pi) * g2rad
        return mu + result * sigma

    def randbytes(self, n: int) -> bytes:
        """Return `n` random bytes: CPython's `getrandbits(n * 8)` laid out
        little-endian. That integer is built from 32-bit output words, the
        first word being the least significant; the last word, when `n` is
        not a multiple of 4, supplies only its top `8 * (n % 4)` bits. The
        draws here are those same words in the same order, so the bytes
        match CPython's for every `n`.
        """
        result: bytearray = bytearray()
        if n <= 0:
            return bytes(result)
        remaining: int = n * 8
        while remaining > 0:
            take: int = 32
            if remaining < 32:
                take = remaining
            word: int = self.getrandbits(take)
            nbytes: int = take // 8
            b: int = 0
            while b < nbytes:
                result.append((word >> (b * 8)) & 0xFF)
                b += 1
            remaining -= take
        return bytes(result)


# --- Module-level convenience functions --------------------------------
# Thin delegations to one hidden global `Random` instance, exactly matching
# CPython's own architecture (`Lib/random.py`'s module-level functions are
# bound methods of a hidden global `_inst = Random()`).


def _global_instance() -> Random:
    """The hidden global `Random` instance backing every module-level
    convenience function below -- CPython's own module-level functions are
    exactly this: bound methods of a hidden global `Random()`.

    A lazily-constructed function-local static (a Meyer's singleton), not a
    namespace-scope module variable: `emit_header.cpp` always emits a
    module's namespace-scope variables *after* every one of its functions
    in the generated header (`iface.variables`'s loop follows
    `iface.functions`'s loop unconditionally), so a variable-based `_inst`
    would be invisible to this module's *generic* convenience functions
    (`choice`/`choices`/`shuffle`/`sample`, each emitted header-only,
    inline, C++-template-style -- generics.md §2) at the point their bodies
    are rendered inline in the header, ahead of where the variable's
    `extern` declaration would land.

    A plain function's own *declaration* (this one), by contrast, is
    visible to those same generic bodies: `iface.functions` is a
    `std::map<std::string, ResolvedFunction>` (`interface.h`), so
    `emit_header.cpp`'s per-function loop visits every function in
    alphabetical-by-name order, and this function's leading-underscore
    name sorts ahead of every other name in this module (`choice`,
    `choices`, `gauss`, ... all start with a lowercase letter, which sorts
    after `_` in byte order) -- so its declaration is always already
    emitted by the time any of those generic bodies needs to call it.
    """
    # Immortal: a finalizer or a late thread may still draw from it during static destruction.
    __emit_cpp__("static auto* const inst = new NatPy::rt::Ref<Random>(NatPy::rt::natpy_make_init<Random>());")
    return __emit_cpp__[Random]("*inst")


def seed(a: int | None = None) -> None:
    """Reseed the shared global RNG. `None` (the default) reseeds
    nondeterministically.
    """
    _global_instance().seed(a)


def getstate() -> tuple[int, tuple[int, ...], float | None]:
    """See `Random.getstate`."""
    return _global_instance().getstate()


def setstate(state: tuple[int, tuple[int, ...], float | None]) -> None:
    """See `Random.setstate`."""
    _global_instance().setstate(state)


def random() -> float:
    """Return the next random floating point number in the range [0.0, 1.0)."""
    return _global_instance().random()


def randint(a: int, b: int) -> int:
    """Return a random integer N such that a <= N <= b."""
    return _global_instance().randint(a, b)


def randrange(start: int, stop: int | None = None, step: int = 1) -> int:
    """See `Random.randrange`."""
    return _global_instance().randrange(start, stop, step)


def uniform(a: float, b: float) -> float:
    """Return a random floating point number N such that a <= N <= b
    (or b <= N <= a if b < a). No validation of a <= b, matching CPython.
    """
    return _global_instance().uniform(a, b)


def triangular(low: float = 0.0, high: float = 1.0, mode: float | None = None) -> float:
    """See `Random.triangular`."""
    return _global_instance().triangular(low, high, mode)


def normalvariate(mu: float = 0.0, sigma: float = 1.0) -> float:
    """See `Random.normalvariate`."""
    return _global_instance().normalvariate(mu, sigma)


def lognormvariate(mu: float, sigma: float) -> float:
    """See `Random.lognormvariate`."""
    return _global_instance().lognormvariate(mu, sigma)


def expovariate(lambd: float = 1.0) -> float:
    """See `Random.expovariate`."""
    return _global_instance().expovariate(lambd)


def paretovariate(alpha: float) -> float:
    """See `Random.paretovariate`."""
    return _global_instance().paretovariate(alpha)


def weibullvariate(alpha: float, beta: float) -> float:
    """See `Random.weibullvariate`."""
    return _global_instance().weibullvariate(alpha, beta)


def choice[T](seq: Sequence[T]) -> T:
    """Return a random element from the non-empty sequence *seq*."""
    return _global_instance().choice(seq)


def choices[T](
    population: Sequence[T],
    weights: Sequence[float] | None = None,
    cum_weights: Sequence[float] | None = None,
    k: int = 1,
) -> list[T]:
    """See `Random.choices`."""
    return _global_instance().choices(population, weights, cum_weights, k)


def shuffle[T](seq: list[T]) -> None:
    """Shuffle `seq` in place."""
    _global_instance().shuffle(seq)


def sample[T](population: Sequence[T], k: int) -> list[T]:
    """See `Random.sample`."""
    return _global_instance().sample(population, k)


def getrandbits(k: int) -> int:
    """See `Random.getrandbits`."""
    return _global_instance().getrandbits(k)


def gauss(mu: float = 0.0, sigma: float = 1.0) -> float:
    """See `Random.gauss`."""
    return _global_instance().gauss(mu, sigma)


def randbytes(n: int) -> bytes:
    """Return `n` random bytes."""
    return _global_instance().randbytes(n)
