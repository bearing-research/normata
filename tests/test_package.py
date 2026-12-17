"""The Data Package and everything generated from it agree with the official XSDs, and with each other."""

import json

import jsonschema
import pyarrow.parquet as pq
import pytest
from frictionless import Package
from lxml import etree
from typer.testing import CliRunner

from normata import export, package, parquet, registry, sources, synth, validate, xmlfile, xsd
from normata.cli import app

pytestmark = pytest.mark.usefixtures("official")

FORMATS = sources.names("xsd")
VALUE_CODES = {"type", "length", "digits", "fraction", "nil"}


def test_is_a_valid_data_package():
    d = registry.descriptor()
    assert list(Package.metadata_validate(d)) == []
    by_name = {r["name"]: {f["name"] for f in r["schema"]["fields"]} for r in d["resources"]}
    for r in d["resources"]:
        ts, names = r["schema"], by_name[r["name"]]
        assert set(ts.get("primaryKey", [])) <= names
        for fk in ts.get("foreignKeys", []):
            assert set(fk["fields"]) <= names
            assert set(fk["reference"]["fields"]) <= by_name[fk["reference"]["resource"]]


def test_field_copies_match_definitions():
    d = registry.descriptor()
    defs = {e["id"]: e for e in d["cicpa:elements"]}
    for r in d["resources"]:
        for f in r["schema"]["fields"]:
            if "cicpa:id" in f:
                e = defs[f["cicpa:id"]]
                for k in package.ELEMENT_KEYS:
                    assert f.get(f"cicpa:{k}", f["name"] if k == "en" else None) == e[k], (r["name"], f["name"], k)


@pytest.mark.parametrize("fmt", FORMATS)
def test_package_describes_the_official_xsd(fmt):
    assert package.schema(fmt) == xsd.official(fmt)


@pytest.mark.parametrize("fmt", FORMATS)
def test_generated_xsd_is_equivalent(fmt):
    data = export.xsd_bytes(fmt)
    assert xsd.parse_bytes(data) == xsd.official(fmt)
    schema = etree.XMLSchema(etree.fromstring(data, xsd.PARSER))
    assert schema.validate(etree.parse(str(sources.path("example", fmt)))), schema.error_log
    assert b"documentation" not in data  # CICPA's prose stays out


@pytest.fixture(scope="module")
def broken(tmp_path_factory):
    """Synthetic files for every format, conforming and broken one change at a time."""
    d = tmp_path_factory.mktemp("synth")
    good = synth.generate(FORMATS, d / "good", seed=3, rows=3)
    return good, [d / "broken" / b.file for b in synth.break_files(good, d / "broken", seed=3)]


def test_generated_and_official_xsd_agree_on_broken_files(broken):
    good, bad = broken
    for p in map(str, [*good, *bad]):
        fmt, _ = xmlfile.read(p)
        doc = etree.parse(p)
        ours = etree.XMLSchema(etree.fromstring(export.xsd_bytes(fmt), xsd.PARSER)).validate(doc)
        assert ours == xsd.official_validator(fmt).validate(doc), p


def _json_errors(path) -> set[tuple[str, int, str]]:
    """(entity, row number, field) of every value JSON Schema refuses."""
    fmt, rows = xmlfile.read(path)
    out, numbers = set(), {}
    for row in rows:
        n = numbers[row.entity] = numbers.get(row.entity, 0) + 1
        v = jsonschema.Draft202012Validator(_schema(fmt, row.entity))
        for e in v.iter_errors(export.json_record(fmt, row.entity, row.values)):
            if e.path:
                out.add((row.entity, n, str(e.path[0])))
    return out


_cache: dict = {}


def _schema(fmt, entity):
    if (fmt, entity) not in _cache:
        _cache[(fmt, entity)] = export.json_schema(fmt, entity)
    return _cache[(fmt, entity)]


@pytest.mark.parametrize("fmt", FORMATS)
def test_json_schema_accepts_the_examples(fmt):
    assert _json_errors(sources.path("example", fmt)) == set()


def test_json_schema_agrees_with_the_validator(broken):
    good, bad = broken
    for p in good:
        assert _json_errors(p) == set(), p
    checked = 0
    for b in bad:
        r = validate.validate([b], lxml_check=False)
        want = {(f.entity, f.row, f.element) for f in r.findings if f.basis == "xsd" and f.code in VALUE_CODES}
        kinds = {f.code for f in r.findings if f.basis == "xsd"}
        if kinds <= VALUE_CODES:  # structure breakages (missing, repeated, order …) are not one record's values
            assert _json_errors(b) == want, b
            checked += bool(want)
    assert checked > 50  # of the 184 broken files, those that break one value


def test_decimal_pattern_agrees_with_the_validator():
    import random
    import re

    from normata import values

    rnd = random.Random(5)
    for total, fraction in [(20, 4), (5, 2), (3, 0), (None, 2), (None, None), (10, None), (1, 0), (2, 2)]:
        pat = re.compile(export.decimal_pattern(total, fraction))
        f = xsd.Field("x", "xs:decimal", False, total_digits=total, fraction_digits=fraction)
        for _ in range(3000):
            v = "".join(rnd.choice("0000123456789.+-") for _ in range(rnd.randint(0, 9)))
            assert bool(pat.search(v)) == (not values.check_xsd(f, v, False)), (total, fraction, v)


@pytest.mark.parametrize("fmt", FORMATS)
def test_arrow_schema_is_the_parquet_files(fmt, tmp_path):
    parquet.to_parquet(sources.path("example", fmt), tmp_path)
    for ent in package.schema(fmt).order:
        p = tmp_path / f"{ent}.parquet"
        if p.exists():
            assert pq.read_schema(p).equals(export.arrow_schema(fmt, ent), check_metadata=True)
        for f in package.schema(fmt).entities[ent]:
            assert parquet.arrow_type(f) == parquet.arrow_type(
                next(o for o in xsd.official(fmt).entities[ent] if o.name == f.name)
            )


def test_arrow_decimal_precision():
    t = export.arrow_schema("GL", "GL_Trial_Balance").field("Beginning_Functional_Amount").type
    f = next(f for f in package.schema("GL").entities["GL_Trial_Balance"] if f.name == "Beginning_Functional_Amount")
    assert f.total_digits is not None and f.fraction_digits is not None
    assert (t.precision, t.scale) == (f.total_digits + f.fraction_digits, f.fraction_digits)


def test_export_cli(tmp_path):
    r = CliRunner().invoke(app, ["export", "-o", str(tmp_path), "GL"])
    assert r.exit_code == 0, r.output
    assert xsd.parse(tmp_path / "xsd" / "GL.xsd") == xsd.official("GL")
    js = json.loads((tmp_path / "json-schema" / "GL" / "GL_Details.json").read_text(encoding="utf-8"))
    assert js["$schema"] == export.JSON_SCHEMA
    assert pq.read_schema(tmp_path / package.resource("GL", "GL_Details")["path"]).equals(
        export.arrow_schema("GL", "GL_Details")
    )
    assert json.loads((tmp_path / "datapackage.json").read_text(encoding="utf-8")) == registry.descriptor()
    r = CliRunner().invoke(app, ["export", "-o", str(tmp_path), "NOPE"])
    assert r.exit_code == 2
