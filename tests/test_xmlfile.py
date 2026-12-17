import datetime as dt
from decimal import Decimal

import pytest

from normata import sources, validate, xmlfile

pytestmark = pytest.mark.usefixtures("official")


@pytest.mark.parametrize("name", sources.names("example"))
def test_round_trip(name, tmp_path):
    fmt, rows = xmlfile.read(sources.path("example", name))
    rows = [(r.entity, r.values) for r in rows]
    out = tmp_path / f"{name}.xml"
    assert xmlfile.write(out, fmt, rows) == len(rows)
    assert [(r.entity, r.values) for r in xmlfile.read(out)[1]] == rows
    r = validate.validate([out])
    assert r.conforms and r.files[0].xsd_valid


def test_write_sorts_and_fills(tmp_path):
    out = tmp_path / "gl.xml"
    rows = [
        ("GL_Details", {"Journal_ID": "J1"}),
        ("GL_Trial_Balance", {"GL_Account_Number": "1001", "Beginning_Functional_Amount": Decimal("1.50")}),
    ]
    xmlfile.write(out, "GL", rows)
    got = [(r.entity, r.values) for r in xmlfile.read(out)[1]]
    assert [e for e, _ in got] == ["GL_Trial_Balance", "GL_Details"]
    tb = got[0][1]
    assert tb["Beginning_Functional_Amount"] == "1.50"
    assert tb["Balance_As_Of_Date"] is None  # nillable, not given: xsi:nil
    assert tb["Fiscal_Year"] == ""  # not nillable, not given: empty, so validation reports it
    r = validate.validate([out])
    assert not r.conforms
    assert any(f.element == "Fiscal_Year" and f.code == "length" for f in r.findings)


def test_write_refuses(tmp_path):
    with pytest.raises(xmlfile.WriteError, match="not an entity"):
        xmlfile.write(tmp_path / "x.xml", "GL", [("Nope", {})])
    with pytest.raises(xmlfile.WriteError, match="no element"):
        xmlfile.write(tmp_path / "x.xml", "GL", [("GL_Details", {"Nope": 1})])
    with pytest.raises(xmlfile.WriteError, match="GL_Details row 1, Journal_ID"):
        xmlfile.write(tmp_path / "x.xml", "GL", [("GL_Details", {"Journal_ID": "a\x01b"})])
    with pytest.raises(xmlfile.WriteError, match="grouped"):
        xmlfile.write(tmp_path / "x.xml", "GL", [("GL_Details", {}), ("GL_Trial_Balance", {})], grouped=True)
    assert not (tmp_path / "x.xml").exists()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (True, "true"),
        (12, "12"),
        (Decimal("1E+2"), "100"),
        (dt.date(2026, 1, 2), "2026-01-02"),
        (dt.datetime(2026, 1, 2, 3, 4, 5), "2026-01-02T03:04:05"),
        (dt.time(3, 4, 5, 6), "03:04:05.000006"),
        (None, None),
    ],
)
def test_lexical(value, text):
    assert xmlfile.lexical(value) == text


def test_lexical_refuses():
    with pytest.raises(xmlfile.WriteError):
        xmlfile.lexical(1.5)
    with pytest.raises(xmlfile.WriteError):
        xmlfile.lexical(Decimal("NaN"))
