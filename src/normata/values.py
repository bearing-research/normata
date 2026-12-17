"""Checks on one value: against an XSD field (XML Schema 1.0 lexical rules for the six types CICPA uses) and against
the standard text's representation (C..25, N..22,4, YYYY-MM-DD, 必选).

Each check returns problems as (code, detail) pairs; validate.py turns them into findings. Codes:
  nil       xsi:nil on an element that is not nillable
  content   xsi:nil on an element that has content
  type      the value is not a valid value of the type (not a number, not a date, …)
  length    too long, too short, or not the exact length
  digits    more digits in total than allowed
  fraction  more digits after the decimal point than allowed
  required  the text says 必选 and the value is empty or nil
"""

from __future__ import annotations

import calendar
import re

from normata.registry import Representation
from normata.xsd import Field

Problem = tuple[str, str]

_DEC = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)")
_TZ = r"(Z|[+-](\d{2}):(\d{2}))?"
_YEAR = r"(-?)([1-9]\d{4,}|\d{4})"  # more than four digits only without a leading zero
_DATE = re.compile(_YEAR + r"-(\d{2})-(\d{2})" + _TZ)
_TIME = re.compile(r"(\d{2}):(\d{2}):(\d{2})(\.\d+)?" + _TZ)
_DATETIME = re.compile(_YEAR + r"-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d+)?" + _TZ)
_COMPACT = re.compile(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})")

# the XSD type a text representation corresponds to; a column whose XSD has another type is a conflict, and its
# values are checked by the XSD alone (the text's format cannot hold for a value the XSD accepts)
KIND_BASE = {
    "string": "xs:string",
    "decimal": "xs:decimal",
    "integer": "xs:decimal",
    "boolean": "xs:boolean",
    "date": "xs:date",
    "time": "xs:time",
    "datetime": "xs:dateTime",
    "compact_datetime": None,
}


def _tz_ok(m: re.Match, first: int) -> bool:
    if m.group(first) in (None, "Z"):
        return True
    h, mi = int(m.group(first + 1)), int(m.group(first + 2))
    return mi <= 59 and (h < 14 or (h == 14 and mi == 0))


def _date_ok(year: str, month: str, day: str) -> bool:
    y, mo, d = int(year), int(month), int(day)
    if y == 0 or not 1 <= mo <= 12:
        return False
    days = calendar.monthrange(y if y > 0 else 2000, mo)[1] if 1 <= y <= 9999 else (29 if mo == 2 else 31)
    return 1 <= d <= days


def _time_ok(h: str, mi: str, s: str, frac: str | None) -> bool:
    if (h, mi, s) == ("24", "00", "00"):
        return not frac or set(frac[1:]) == {"0"}
    return int(h) <= 23 and int(mi) <= 59 and int(s) <= 59


def lexical(base: str, value: str) -> bool:
    """Whether value is in the lexical space of base (after whitespace collapse, where the type collapses)."""
    if base == "xs:string":
        return True
    v = value.strip(" \t\n\r")
    if base == "xs:decimal":
        return bool(_DEC.fullmatch(v))
    if base == "xs:boolean":
        return v in ("true", "false", "1", "0")
    if base == "xs:date":
        m = _DATE.fullmatch(v)
        return bool(m) and _date_ok(m[2], m[3], m[4]) and _tz_ok(m, 5)
    if base == "xs:time":
        m = _TIME.fullmatch(v)
        return bool(m) and _time_ok(m[1], m[2], m[3], m[4]) and _tz_ok(m, 5)
    if base == "xs:dateTime":
        m = _DATETIME.fullmatch(v)
        return bool(m) and _date_ok(m[2], m[3], m[4]) and _time_ok(m[5], m[6], m[7], m[8]) and _tz_ok(m, 9)
    raise ValueError(base)


def digits(value: str) -> tuple[int, int]:
    """(total digits, fraction digits) of a decimal's value: leading zeros and trailing fractional zeros do not count."""
    v = value.strip(" \t\n\r").lstrip("+-")
    whole, _, frac = v.partition(".")
    whole, frac = whole.lstrip("0"), frac.rstrip("0")
    return max(len(whole) + len(frac), 1), len(frac)


def check_xsd(f: Field, value: str | None, nil: bool) -> list[Problem]:
    """Problems with a value against its XSD field. value is the element's text ('' when empty); nil is xsi:nil."""
    if nil:
        out = [] if f.nillable else [("nil", "xsi:nil on an element that is not nillable")]
        if value:
            out.append(("content", "xsi:nil on an element with content"))
        return out
    v = value or ""
    if not lexical(f.base, v):
        return [("type", f"not a valid {f.base}")]
    out: list[Problem] = []
    if f.base == "xs:string":
        n = len(v)
        if f.length is not None and n != f.length:
            out.append(("length", f"length {n}, XSD length {f.length}"))
        if f.max_length is not None and n > f.max_length:
            out.append(("length", f"length {n}, XSD maxLength {f.max_length}"))
        if f.min_length is not None and n < f.min_length:
            out.append(("length", f"length {n}, XSD minLength {f.min_length}"))
    elif f.base == "xs:decimal":
        total, frac = digits(v)
        if f.total_digits is not None and total > f.total_digits:
            out.append(("digits", f"{total} digits, XSD totalDigits {f.total_digits}"))
        if f.fraction_digits is not None and frac > f.fraction_digits:
            out.append(("fraction", f"{frac} decimal places, XSD fractionDigits {f.fraction_digits}"))
    return out


def comparable(r: Representation, f: Field) -> bool:
    """Whether the text's representation and the XSD's type are of the same kind, so the text's format can be checked
    on a value the XSD holds."""
    return KIND_BASE[r.kind] == f.base


def check_text(r: Representation, required: bool, f: Field, value: str | None, nil: bool) -> list[Problem]:
    """Problems with a value against the standard text: 必选, and the representation where it is of the same kind as
    the XSD's type."""
    v = "" if nil else (value or "")
    if not v.strip():
        return [("required", "empty, but 必选 in the standard text")] if required else []
    if not comparable(r, f):
        return []
    out: list[Problem] = []
    if r.kind == "string":
        n = len(v)
        if r.length is not None and n != r.length:
            out.append(("length", f"length {n}, text C{r.length}"))
        if r.max_length is not None and n > r.max_length:
            out.append(("length", f"length {n}, text C..{r.max_length}"))
    elif r.kind in ("decimal", "integer"):
        if lexical("xs:decimal", v):
            total, frac = digits(v)
            if r.total_digits is not None and total > r.total_digits:
                out.append(("digits", f"{total} digits, text N..{r.total_digits}"))
            if r.fraction_digits is not None and frac > r.fraction_digits:
                out.append(("fraction", f"{frac} decimal places, text allows {r.fraction_digits}"))
    return out
