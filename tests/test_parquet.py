import datetime as dt
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner

from normata import parquet, sources, validate, xmlfile, xsd
from normata.cli import app

pytestmark = pytest.mark.usefixtures("official")


def _typed(name, path):
    schema = xsd.official(name)
    out = []
    for r in xmlfile.read(path)[1]:
        fields = {f.name: f for f in schema.entities[r.entity]}
        out.append((r.entity, {k: parquet._value(fields[k], v) for k, v in r.values.items()}))
    return out


@pytest.mark.parametrize("name", sources.names("example"))
def test_round_trip(name, tmp_path):
    src = sources.path("example", name)
    counts = parquet.to_parquet(src, tmp_path / "pq")
    out = tmp_path / f"{name}.xml"
    assert parquet.from_parquet(tmp_path / "pq", name, out) == sum(counts.values())
    assert _typed(name, out) == _typed(name, src)
    assert validate.validate([out]).conforms


def test_types_and_metadata(tmp_path):
    parquet.to_parquet(sources.path("example", "GL"), tmp_path)
    t = pq.read_table(tmp_path / "GL_Trial_Balance.parquet")
    assert str(t.schema.field("Beginning_Functional_Amount").type) == "decimal128(26, 4)"
    assert str(t.schema.field("Balance_As_Of_Date").type) == "date32[day]"
    f = t.schema.field("GL_Account_Number")
    assert f.metadata[b"element_id"] == b"010107001"
    assert f.metadata[b"zh"].decode() == "会计科目编号"
    assert t.schema.metadata[b"format"] == b"GL"
    row = t.to_pylist()[0]
    assert row["Beginning_Functional_Amount"] == Decimal("100.0000")
    assert row["Balance_As_Of_Date"] == dt.date(2021, 10, 31)


def test_bad_value_named(tmp_path, example):
    p = example("GL")
    p.write_text(p.read_text(encoding="utf-8").replace(">100<", ">abc<", 1), encoding="utf-8")
    with pytest.raises(parquet.ConversionError, match=r"GL_Trial_Balance row 1, Beginning_Functional_Amount"):
        parquet.to_parquet(p, tmp_path / "pq")
    assert not list((tmp_path / "pq").iterdir())


def test_time_zone_refused():
    f = xsd.Field("T", "xs:dateTime", True)
    with pytest.raises(parquet.ConversionError, match="time zone"):
        parquet._value(f, "2026-01-01T00:00:00+08:00")


def test_wrong_format_refused(tmp_path):
    parquet.to_parquet(sources.path("example", "GL"), tmp_path / "pq")
    with pytest.raises(parquet.ConversionError, match="not entities of BAS"):
        parquet.from_parquet(tmp_path / "pq", "BAS", tmp_path / "x.xml")


def test_cli(tmp_path):
    runner = CliRunner()
    r = runner.invoke(app, ["to-parquet", str(sources.path("example", "PPE")), "-o", str(tmp_path / "pq")])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["from-parquet", str(tmp_path / "pq"), "--format", "PPE", "-o", str(tmp_path / "p.xml")])
    assert r.exit_code == 0, r.output
    assert validate.validate([tmp_path / "p.xml"]).conforms


def test_decimal_with_every_digit_before_the_point():
    f = xsd.Field("A", "xs:decimal", True, total_digits=22, fraction_digits=4)
    v = Decimal("1234567890123456789012")
    t = pa.Table.from_pylist([{"A": v}], schema=pa.schema([pa.field("A", parquet.arrow_type(f))]))
    assert t.to_pylist()[0]["A"] == v


def test_sub_microsecond_refused():
    f = xsd.Field("T", "xs:time", True)
    assert parquet._value(f, "10:00:00.1234560") == dt.time(10, 0, 0, 123456)
    with pytest.raises(parquet.ConversionError, match="microsecond"):
        parquet._value(f, "10:00:00.1234567")


def test_stale_entity_removed(tmp_path):
    out = tmp_path / "pq"
    out.mkdir()
    (out / "GL_Details.parquet").write_bytes(b"old")
    p = tmp_path / "gl.xml"
    xmlfile.write(p, "GL", [("GL_Trial_Balance", {"GL_Account_Number": "1001"})])
    parquet.to_parquet(p, out)
    assert sorted(x.name for x in out.iterdir()) == ["GL_Trial_Balance.parquet"]


def test_empty_or_missing_dir_refused(tmp_path):
    with pytest.raises(parquet.ConversionError, match="not a directory"):
        parquet.from_parquet(tmp_path / "nope", "GL", tmp_path / "x.xml")
    with pytest.raises(parquet.ConversionError, match="no <entity>.parquet"):
        parquet.from_parquet(tmp_path, "GL", tmp_path / "x.xml")


def test_malformed_xml(tmp_path):
    p = tmp_path / "bad.xml"
    p.write_text("<GL><GL_Details>", encoding="utf-8")
    r = CliRunner().invoke(app, ["to-parquet", str(p), "-o", str(tmp_path / "pq")])
    assert r.exit_code == 2
    assert "normata:" in r.output
