# natpy-test: kind=case expect=run
# summary: a `match` of more cases than a C++ compiler nests blocks (MSVC: 128), with values, captures and guards
# exercises: 03-semantics/pattern-matching.md §10

from __future__ import annotations
from dataclasses import dataclass

from test_registry import ITestRegistry


@dataclass
class Item:
    key: int
    name: str


def number(n: int) -> int:
    match n:
        case 0:
            return 1
        case 1:
            return 4
        case 2:
            return 7
        case 3:
            return 10
        case 4:
            return 13
        case 5:
            return 16
        case 6:
            return 19
        case 7:
            return 22
        case 8:
            return 25
        case 9:
            return 28
        case 10:
            return 31
        case 11:
            return 34
        case 12:
            return 37
        case 13:
            return 40
        case 14:
            return 43
        case 15:
            return 46
        case 16:
            return 49
        case 17:
            return 52
        case 18:
            return 55
        case 19:
            return 58
        case 20:
            return 61
        case 21:
            return 64
        case 22:
            return 67
        case 23:
            return 70
        case 24:
            return 73
        case 25:
            return 76
        case 26:
            return 79
        case 27:
            return 82
        case 28:
            return 85
        case 29:
            return 88
        case 30:
            return 91
        case 31:
            return 94
        case 32:
            return 97
        case 33:
            return 100
        case 34:
            return 103
        case 35:
            return 106
        case 36:
            return 109
        case 37:
            return 112
        case 38:
            return 115
        case 39:
            return 118
        case 40:
            return 121
        case 41:
            return 124
        case 42:
            return 127
        case 43:
            return 130
        case 44:
            return 133
        case 45:
            return 136
        case 46:
            return 139
        case 47:
            return 142
        case 48:
            return 145
        case 49:
            return 148
        case 50:
            return 151
        case 51:
            return 154
        case 52:
            return 157
        case 53:
            return 160
        case 54:
            return 163
        case 55:
            return 166
        case 56:
            return 169
        case 57:
            return 172
        case 58:
            return 175
        case 59:
            return 178
        case 60:
            return 181
        case 61:
            return 184
        case 62:
            return 187
        case 63:
            return 190
        case 64:
            return 193
        case 65:
            return 196
        case 66:
            return 199
        case 67:
            return 202
        case 68:
            return 205
        case 69:
            return 208
        case 70:
            return 211
        case 71:
            return 214
        case 72:
            return 217
        case 73:
            return 220
        case 74:
            return 223
        case 75:
            return 226
        case 76:
            return 229
        case 77:
            return 232
        case 78:
            return 235
        case 79:
            return 238
        case 80:
            return 241
        case 81:
            return 244
        case 82:
            return 247
        case 83:
            return 250
        case 84:
            return 253
        case 85:
            return 256
        case 86:
            return 259
        case 87:
            return 262
        case 88:
            return 265
        case 89:
            return 268
        case 90:
            return 271
        case 91:
            return 274
        case 92:
            return 277
        case 93:
            return 280
        case 94:
            return 283
        case 95:
            return 286
        case 96:
            return 289
        case 97:
            return 292
        case 98:
            return 295
        case 99:
            return 298
        case 100:
            return 301
        case 101:
            return 304
        case 102:
            return 307
        case 103:
            return 310
        case 104:
            return 313
        case 105:
            return 316
        case 106:
            return 319
        case 107:
            return 322
        case 108:
            return 325
        case 109:
            return 328
        case 110:
            return 331
        case 111:
            return 334
        case 112:
            return 337
        case 113:
            return 340
        case 114:
            return 343
        case 115:
            return 346
        case 116:
            return 349
        case 117:
            return 352
        case 118:
            return 355
        case 119:
            return 358
        case 120:
            return 361
        case 121:
            return 364
        case 122:
            return 367
        case 123:
            return 370
        case 124:
            return 373
        case 125:
            return 376
        case 126:
            return 379
        case 127:
            return 382
        case 128:
            return 385
        case 129:
            return 388
        case 130:
            return 391
        case 131:
            return 394
        case 132:
            return 397
        case 133:
            return 400
        case 134:
            return 403
        case 135:
            return 406
        case 136:
            return 409
        case 137:
            return 412
        case 138:
            return 415
        case 139:
            return 418
        case 140:
            return 421
        case 141:
            return 424
        case 142:
            return 427
        case 143:
            return 430
        case 144:
            return 433
        case 145:
            return 436
        case 146:
            return 439
        case 147:
            return 442
        case 148:
            return 445
        case 149:
            return 448
        case _:
            return -1


def item(i: Item) -> str:
    match i:
        case Item(0, name=n) if n != "":
            return n + "!0"
        case Item(1, name):
            return name + "1"
        case Item(2, name=n) if n != "":
            return n + "!2"
        case Item(3, name):
            return name + "3"
        case Item(4, name=n) if n != "":
            return n + "!4"
        case Item(5, name):
            return name + "5"
        case Item(6, name=n) if n != "":
            return n + "!6"
        case Item(7, name):
            return name + "7"
        case Item(8, name=n) if n != "":
            return n + "!8"
        case Item(9, name):
            return name + "9"
        case Item(10, name=n) if n != "":
            return n + "!10"
        case Item(11, name):
            return name + "11"
        case Item(12, name=n) if n != "":
            return n + "!12"
        case Item(13, name):
            return name + "13"
        case Item(14, name=n) if n != "":
            return n + "!14"
        case Item(15, name):
            return name + "15"
        case Item(16, name=n) if n != "":
            return n + "!16"
        case Item(17, name):
            return name + "17"
        case Item(18, name=n) if n != "":
            return n + "!18"
        case Item(19, name):
            return name + "19"
        case Item(20, name=n) if n != "":
            return n + "!20"
        case Item(21, name):
            return name + "21"
        case Item(22, name=n) if n != "":
            return n + "!22"
        case Item(23, name):
            return name + "23"
        case Item(24, name=n) if n != "":
            return n + "!24"
        case Item(25, name):
            return name + "25"
        case Item(26, name=n) if n != "":
            return n + "!26"
        case Item(27, name):
            return name + "27"
        case Item(28, name=n) if n != "":
            return n + "!28"
        case Item(29, name):
            return name + "29"
        case Item(30, name=n) if n != "":
            return n + "!30"
        case Item(31, name):
            return name + "31"
        case Item(32, name=n) if n != "":
            return n + "!32"
        case Item(33, name):
            return name + "33"
        case Item(34, name=n) if n != "":
            return n + "!34"
        case Item(35, name):
            return name + "35"
        case Item(36, name=n) if n != "":
            return n + "!36"
        case Item(37, name):
            return name + "37"
        case Item(38, name=n) if n != "":
            return n + "!38"
        case Item(39, name):
            return name + "39"
        case Item(40, name=n) if n != "":
            return n + "!40"
        case Item(41, name):
            return name + "41"
        case Item(42, name=n) if n != "":
            return n + "!42"
        case Item(43, name):
            return name + "43"
        case Item(44, name=n) if n != "":
            return n + "!44"
        case Item(45, name):
            return name + "45"
        case Item(46, name=n) if n != "":
            return n + "!46"
        case Item(47, name):
            return name + "47"
        case Item(48, name=n) if n != "":
            return n + "!48"
        case Item(49, name):
            return name + "49"
        case Item(50, name=n) if n != "":
            return n + "!50"
        case Item(51, name):
            return name + "51"
        case Item(52, name=n) if n != "":
            return n + "!52"
        case Item(53, name):
            return name + "53"
        case Item(54, name=n) if n != "":
            return n + "!54"
        case Item(55, name):
            return name + "55"
        case Item(56, name=n) if n != "":
            return n + "!56"
        case Item(57, name):
            return name + "57"
        case Item(58, name=n) if n != "":
            return n + "!58"
        case Item(59, name):
            return name + "59"
        case Item(60, name=n) if n != "":
            return n + "!60"
        case Item(61, name):
            return name + "61"
        case Item(62, name=n) if n != "":
            return n + "!62"
        case Item(63, name):
            return name + "63"
        case Item(64, name=n) if n != "":
            return n + "!64"
        case Item(65, name):
            return name + "65"
        case Item(66, name=n) if n != "":
            return n + "!66"
        case Item(67, name):
            return name + "67"
        case Item(68, name=n) if n != "":
            return n + "!68"
        case Item(69, name):
            return name + "69"
        case Item(70, name=n) if n != "":
            return n + "!70"
        case Item(71, name):
            return name + "71"
        case Item(72, name=n) if n != "":
            return n + "!72"
        case Item(73, name):
            return name + "73"
        case Item(74, name=n) if n != "":
            return n + "!74"
        case Item(75, name):
            return name + "75"
        case Item(76, name=n) if n != "":
            return n + "!76"
        case Item(77, name):
            return name + "77"
        case Item(78, name=n) if n != "":
            return n + "!78"
        case Item(79, name):
            return name + "79"
        case Item(80, name=n) if n != "":
            return n + "!80"
        case Item(81, name):
            return name + "81"
        case Item(82, name=n) if n != "":
            return n + "!82"
        case Item(83, name):
            return name + "83"
        case Item(84, name=n) if n != "":
            return n + "!84"
        case Item(85, name):
            return name + "85"
        case Item(86, name=n) if n != "":
            return n + "!86"
        case Item(87, name):
            return name + "87"
        case Item(88, name=n) if n != "":
            return n + "!88"
        case Item(89, name):
            return name + "89"
        case Item(90, name=n) if n != "":
            return n + "!90"
        case Item(91, name):
            return name + "91"
        case Item(92, name=n) if n != "":
            return n + "!92"
        case Item(93, name):
            return name + "93"
        case Item(94, name=n) if n != "":
            return n + "!94"
        case Item(95, name):
            return name + "95"
        case Item(96, name=n) if n != "":
            return n + "!96"
        case Item(97, name):
            return name + "97"
        case Item(98, name=n) if n != "":
            return n + "!98"
        case Item(99, name):
            return name + "99"
        case Item(100, name=n) if n != "":
            return n + "!100"
        case Item(101, name):
            return name + "101"
        case Item(102, name=n) if n != "":
            return n + "!102"
        case Item(103, name):
            return name + "103"
        case Item(104, name=n) if n != "":
            return n + "!104"
        case Item(105, name):
            return name + "105"
        case Item(106, name=n) if n != "":
            return n + "!106"
        case Item(107, name):
            return name + "107"
        case Item(108, name=n) if n != "":
            return n + "!108"
        case Item(109, name):
            return name + "109"
        case Item(110, name=n) if n != "":
            return n + "!110"
        case Item(111, name):
            return name + "111"
        case Item(112, name=n) if n != "":
            return n + "!112"
        case Item(113, name):
            return name + "113"
        case Item(114, name=n) if n != "":
            return n + "!114"
        case Item(115, name):
            return name + "115"
        case Item(116, name=n) if n != "":
            return n + "!116"
        case Item(117, name):
            return name + "117"
        case Item(118, name=n) if n != "":
            return n + "!118"
        case Item(119, name):
            return name + "119"
        case Item(120, name=n) if n != "":
            return n + "!120"
        case Item(121, name):
            return name + "121"
        case Item(122, name=n) if n != "":
            return n + "!122"
        case Item(123, name):
            return name + "123"
        case Item(124, name=n) if n != "":
            return n + "!124"
        case Item(125, name):
            return name + "125"
        case Item(126, name=n) if n != "":
            return n + "!126"
        case Item(127, name):
            return name + "127"
        case Item(128, name=n) if n != "":
            return n + "!128"
        case Item(129, name):
            return name + "129"
        case Item(130, name=n) if n != "":
            return n + "!130"
        case Item(131, name):
            return name + "131"
        case Item(132, name=n) if n != "":
            return n + "!132"
        case Item(133, name):
            return name + "133"
        case Item(134, name=n) if n != "":
            return n + "!134"
        case Item(135, name):
            return name + "135"
        case Item(136, name=n) if n != "":
            return n + "!136"
        case Item(137, name):
            return name + "137"
        case Item(138, name=n) if n != "":
            return n + "!138"
        case Item(139, name):
            return name + "139"
        case Item(140, name=n) if n != "":
            return n + "!140"
        case Item(141, name):
            return name + "141"
        case Item(142, name=n) if n != "":
            return n + "!142"
        case Item(143, name):
            return name + "143"
        case Item(144, name=n) if n != "":
            return n + "!144"
        case Item(145, name):
            return name + "145"
        case Item(146, name=n) if n != "":
            return n + "!146"
        case Item(147, name):
            return name + "147"
        case Item(148, name=n) if n != "":
            return n + "!148"
        case Item(149, name):
            return name + "149"
        case Item(name=rest):
            return rest


def test_many_cases() -> None:
    assert [number(n) for n in [0, 1, 149, 150]] == [1, 4, 448, -1]
    assert item(Item(0, "a")) == "a!0"
    assert item(Item(0, "")) == ""
    assert item(Item(149, "b")) == "b149"
    assert item(Item(148, "c")) == "c!148"
    assert item(Item(500, "d")) == "d"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_many_cases, test_many_cases.__name__)
