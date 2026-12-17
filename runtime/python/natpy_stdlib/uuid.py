"""uuid -- a flat 128-bit UUID value type, plus random (version-4) UUIDs.

``UUID`` gets the same
small ``@value_type`` treatment as ``builtins.range`` (05-stdlib/builtins.md
§3a `range`): a flat, no-vtable struct, here storing its 128 bits as two raw
``uint64_t`` halves (class-body ``__emit_cpp__`` raw fields -- the same
raw-field pattern ``bytes``/``bytearray`` use in ``builtins.py``, e.g.
``bytearray``'s ``protected: std::vector<uint8_t> _storage;``)
rather than as two ordinary NatPy ``int`` (``int64_t``) fields. Unsigned
64-bit halves keep every bit-shift/mask in ``uuid4()``'s RFC 4122
version/variant fixup well-defined C++, with no signed-shift/sign-extension
pitfalls a pair of ``int64_t`` fields would risk.

``uuid4()`` reuses ``random``'s shared global RNG core
(``<natpy_rt/random.h>``'s ``natpy_rt_random_u64()``) rather than standing up
a separate CSPRNG -- session/lobby identifiers don't need cryptographic
secrecy, so a second generator stack would be pure overhead with no real
benefit.

Deliberate scope reduction vs. CPython's ``uuid.UUID``: there is no
constructor that parses an arbitrary string/bytes/int/fields tuple the way
CPython's real ``UUID.__init__`` does. ``@dataclass(init=False)`` + a
hand-written ``__init__`` *is* available now for a ``@value_type`` class
(value-vs-reference.md §2a, as used by ``datetime``'s three types), but it
does not fit ``UUID`` cleanly: the 128 bits are stored as two raw
``__emit_cpp__`` ``uint64_t`` halves (``_hi``/``_lo``), not NatPy dataclass
fields, so a Python ``__init__`` body has no statically-visible attribute to
assign -- and switching the storage to two signed ``int`` (``int64_t``)
fields would reintroduce exactly the signed-shift / sign-extension pitfalls
in ``uuid4()``'s RFC 4122 fixups that the raw unsigned halves exist to
avoid. So the scope reduction stands: the one constructor path is the raw
C++ two-``uint64_t``-halves constructor below, used only by ``uuid4()``
internally. Nothing outside this module can build a ``UUID`` with
caller-chosen bits.

``.hex`` / ``.urn`` / ``.version`` / ``.variant`` are ``@property`` (as in
CPython) -- ``@property`` getters are supported on a ``@value_type``
(value-vs-reference.md §7). ``.int`` / ``.bytes`` / ``.fields`` /
``.time_low`` etc. are out of scope (they need a 128-bit int or a ``bytes``
object). The static descriptor form (``UUID.hex.fget(u)``) is not available
on a value type -- read the property on an instance.
"""
from __future__ import annotations

from dataclasses import dataclass
from natpy import __cpp_include__, __emit_cpp__, __noexcept__, value_type


@dataclass(frozen=True)
@value_type
class UUID:
    __emit_cpp__("""
    protected: uint64_t _hi = 0;
    protected: uint64_t _lo = 0;

    public: UUID(uint64_t hi, uint64_t lo) noexcept : _hi(hi), _lo(lo) {}
    """)

    @property
    @__noexcept__
    def hex(self) -> str:
        """The 32-hex-digit form, lowercase, no dashes."""
        __emit_cpp__("""
        static constexpr char kDigits[16] = {
            '0', '1', '2', '3', '4', '5', '6', '7',
            '8', '9', 'a', 'b', 'c', 'd', 'e', 'f',
        };
        std::string buf(32, '0');
        for (int i = 0; i < 16; ++i) {
            buf[static_cast<size_t>(i)] =
                kDigits[(this->_hi >> static_cast<unsigned>((15 - i) * 4)) & 0xFULL];
        }
        for (int i = 0; i < 16; ++i) {
            buf[static_cast<size_t>(16 + i)] =
                kDigits[(this->_lo >> static_cast<unsigned>((15 - i) * 4)) & 0xFULL];
        }
        return NatPy::rt::natpy_make_ref<NatPy::builtins::str>(std::move(buf));
        """)

    def __str__(self) -> str:
        """Canonical ``8-4-4-4-12`` lowercase dashed form."""
        h: str = self.hex
        return h[0:8] + "-" + h[8:12] + "-" + h[12:16] + "-" + h[16:20] + "-" + h[20:32]

    @property
    def urn(self) -> str:
        """The RFC 4122 URN form, ``urn:uuid:<canonical>``."""
        return "urn:uuid:" + self.__str__()

    @property
    @__noexcept__
    def version(self) -> int:
        """The 4-bit version number (bits 12-15 of the high half)."""
        return __emit_cpp__[int]("static_cast<int64_t>((this->_hi >> 12) & 0xFULL)")

    @property
    @__noexcept__
    def variant(self) -> str:
        """The RFC 4122 variant, as CPython's ``uuid`` spells it."""
        # high nibble of byte 8 == bits 60-63 of the low half
        b: int = __emit_cpp__[int]("static_cast<int64_t>((this->_lo >> 60) & 0xFULL)")
        if b & 8 == 0:
            return "reserved for NCS compatibility"
        if b & 4 == 0:
            return "specified in RFC 4122"
        if b & 2 == 0:
            return "reserved for Microsoft compatibility"
        return "reserved for future definition"

    @__noexcept__
    def __eq__(self, other: UUID) -> bool:
        return __emit_cpp__[bool]("this->_hi == other._hi && this->_lo == other._lo")

    @__noexcept__
    def __hash__(self) -> int:
        return __emit_cpp__[int]("static_cast<int64_t>(this->_hi ^ this->_lo)")


__cpp_include__("<natpy_rt/random.h>")


def uuid4() -> UUID:
    """Generate a random RFC 4122 version-4 UUID.

    Draws 128 raw bits from ``random``'s shared global RNG (two 64-bit
    draws via ``natpy_rt_random_u64()``), then fixes up the 4-bit version
    field and 2-bit variant field in place -- the same two fixups CPython's
    own ``uuid4()`` applies to ``os.urandom(16)``, just phrased over two
    ``uint64_t`` halves instead of a 16-byte buffer:

    - The 128 bits are conceptually 16 bytes, byte 0 (most significant) to
      byte 15 (least significant); ``raw_hi`` holds bytes 0-7, ``raw_lo``
      holds bytes 8-15.
    - Version: byte 6's top nibble (bits 12-15 of ``raw_hi``) is forced to
      ``0100`` (4), marking this a version-4 (random) UUID.
    - Variant: byte 8's top 2 bits (bits 62-63 of ``raw_lo``) are forced to
      ``10``, the RFC 4122 variant.
    """
    __emit_cpp__("""
    uint64_t raw_hi = NatPy::rt::natpy_rt_random_u64();
    uint64_t raw_lo = NatPy::rt::natpy_rt_random_u64();
    raw_hi = (raw_hi & 0xFFFFFFFFFFFF0FFFULL) | 0x0000000000004000ULL;
    raw_lo = (raw_lo & 0x3FFFFFFFFFFFFFFFULL) | 0x8000000000000000ULL;
    return UUID(raw_hi, raw_lo);
    """)
