import pytest

from normata.registry import Representation
from normata.values import check_text, check_xsd, digits, lexical
from normata.xsd import Field


@pytest.mark.parametrize(
    ("base", "value", "ok"),
    [
        ("xs:decimal", "12.50", True),
        ("xs:decimal", " -0.5 ", True),
        ("xs:decimal", ".5", True),
        ("xs:decimal", "1,000", False),
        ("xs:decimal", "", False),
        ("xs:decimal", "1e5", False),
        ("xs:boolean", "true", True),
        ("xs:boolean", "1", True),
        ("xs:boolean", "Y", False),
        ("xs:date", "2024-02-29", True),
        ("xs:date", "2023-02-29", False),
        ("xs:date", "2024-02-29+08:00", True),
        ("xs:date", "2024-2-9", False),
        ("xs:date", "0000-01-01", False),
        ("xs:date", "02024-01-01", False),
        ("xs:date", "12024-01-01", True),
        ("xs:dateTime", "02024-01-31T08:30:00", False),
        ("xs:time", "23:59:59", True),
        ("xs:time", "24:00:00", True),
        ("xs:time", "24:00:01", False),
        ("xs:time", "12:00", False),
        ("xs:dateTime", "2024-01-31T08:30:00", True),
        ("xs:dateTime", "2024-01-31 08:30:00", False),
        ("xs:dateTime", "20240131T083000", False),
        ("xs:string", "", True),
    ],
)
def test_lexical(base, value, ok):
    assert lexical(base, value) is ok


@pytest.mark.parametrize(("value", "want"), [("0012.3400", (4, 2)), ("0", (1, 0)), ("-100", (3, 0)), ("0.001", (3, 3))])
def test_digits(value, want):
    assert digits(value) == want


def test_xsd_string():
    f = Field("X", "xs:string", False, max_length=3)
    assert check_xsd(f, "abc", False) == []
    assert [c for c, _ in check_xsd(f, "abcd", False)] == ["length"]
    assert check_xsd(Field("X", "xs:string", False, length=3), "", False)[0][0] == "length"


def test_xsd_decimal():
    f = Field("X", "xs:decimal", True, total_digits=5, fraction_digits=2)
    assert check_xsd(f, "123.45", False) == []
    assert [c for c, _ in check_xsd(f, "1234.5", False)] == []
    assert [c for c, _ in check_xsd(f, "1234.56", False)] == ["digits"]
    assert [c for c, _ in check_xsd(f, "1.234", False)] == ["fraction"]
    assert [c for c, _ in check_xsd(f, "1234.567", False)] == ["digits", "fraction"]
    assert [c for c, _ in check_xsd(f, "", False)] == ["type"]


def test_xsd_nil():
    assert check_xsd(Field("X", "xs:date", True), "", True) == []
    assert [c for c, _ in check_xsd(Field("X", "xs:date", False), "", True)] == ["nil"]
    assert [c for c, _ in check_xsd(Field("X", "xs:date", True), "2024-01-01", True)] == ["content"]


def test_text_stricter_than_xsd():
    """Remarks: C..25 in the text, maxLength 500 in the XSD: a 30-character value passes the XSD, fails the text."""
    f = Field("Remarks", "xs:string", False, min_length=0, max_length=500)
    r = Representation("string", max_length=25)
    assert check_xsd(f, "x" * 30, False) == []
    assert [c for c, _ in check_text(r, True, f, "x" * 30, False)] == ["length"]
    assert [c for c, _ in check_text(r, True, f, "", False)] == ["required"]
    assert check_text(r, False, f, "", False) == []


def test_text_format_not_checked_when_types_differ():
    """Payment_Time: YYYYMMDDThhmmss in the text, xs:time in the XSD; the XSD's value is not held to the text's form."""
    f = Field("Payment_Time", "xs:time", True)
    assert check_text(Representation("compact_datetime"), False, f, "08:30:00", False) == []
