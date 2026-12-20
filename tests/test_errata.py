"""normata's proposed corrections, applied only on request."""

import json

import pytest
from frictionless import Package
from lxml import etree
from typer.testing import CliRunner

from normata import crosswalk, errata, export, package, sources, spec, validate, xsd
from normata.cli import app

pytestmark = pytest.mark.usefixtures("official")

FORMATS = sources.names("xsd")
# the three fixes that rename or retype an element the official examples fill, under old and new names
CHANGED_IN_EXAMPLES = {"Invoice_date", "Issue_Date", "Marketing_ID", "Campaign_ID", "Payment_Time"}


def test_errata_list():
    rows = errata.load()
    assert len(rows) == 246 and len({e.n for e in rows}) == 246
    assert sum(len(e.xsd_ops) for e in rows) == 133
    assert {e.cls for e in rows} == {"勘误", "建议"}
    # labels of what differs, never the standards' 说明 wording
    assert all(len(e.text_now) <= 40 and len(e.xsd_now) <= 40 for e in rows)


def test_ads_evidence_is_the_crosswalks():
    for e in errata.load():
        assert list(e.ads) == (crosswalk.counterparts(e.xsd, e.table, e.en) if e.table else []), e.n


def _chosen(e: errata.Erratum) -> str | None:
    """必选 or 可选, as an erratum settles an element in its table (None if it settles neither)."""
    for op in e.text_ops:
        if op["op"] == "table_constraint":
            return op["value"]
    for op in e.xsd_ops:
        if op["op"] == "nillable":
            return "可选" if op["value"] == "true" else "必选"
    return None


def test_ads_level_settles_required_or_optional():
    """R7: where ADS has a field with the same meaning in the table, its level decides; partial matches do not."""
    settled = {}
    for e in errata.load():
        direct = {a["level"] for a in e.ads if a["relation"] in ("same", "renamed")}
        if e.problem in ("1a", "1b") and direct:
            assert len(direct) == 1, e.n
            assert _chosen(e) == ("必选" if direct == {1} else "可选"), e.n
            settled[e.n] = e.rule
    assert len(settled) == 15
    assert sorted(n for n, r in settled.items() if r == "R7") == [
        "E049",
        "E050",
        "E051",
        "E056",
        "E057",
        "E058",
        "E082",
        "E083",
    ]


@pytest.mark.parametrize("fmt", FORMATS)
def test_both_ways_of_applying_agree(fmt):
    """The XSD facts with the errata, and the XSD document with the errata as lxml reads it, are the same."""
    root = etree.fromstring(sources.read("xsd", fmt), xsd.PARSER)
    errata.apply_to_tree(root, [op for e in errata.load() for op in e.xsd_ops if op["xsd"] == fmt])
    assert xsd.parse_bytes(etree.tostring(root)) == errata.schema(fmt)


@pytest.mark.parametrize("fmt", FORMATS)
def test_examples_with_errata(fmt):
    r = validate.validate([sources.path("example", fmt)], use_errata=True)
    assert r.to_dict()["errata"] is True
    errors = [f for f in r.findings if f.severity == "error"]
    if fmt in ("SALE", "ECSALE"):
        assert errors and all(f.element in CHANGED_IN_EXAMPLES or f.code == "xsd" for f in errors), errors
        assert {f.element for f in errors if f.element} <= CHANGED_IN_EXAMPLES
    else:
        assert r.conforms, errors


def test_without_errata_nothing_changes():
    assert validate.validate([sources.path("example", "SALE")]).conforms


def test_errata_remove_most_conflicts():
    before = [c for f in FORMATS for c in spec.conflicts(f)]
    after = [c for f in FORMATS for c in spec.conflicts(f, spec.ERRATA)]
    assert len(before) == 363
    assert len(after) < len(before) / 2
    assert not [c for c in after if c.kind in ("type", "digits")]
    # what remains: C..ul against XSD maxLength 2000 (series-wide, not one of the 246), and named gaps
    lengths = [c for c in after if c.kind == "length"]
    assert all(c.text.endswith("C..ul") for c in lengths)
    rest = sorted((c.xsd, c.entity, c.kind) for c in after if c.kind != "length")
    assert all(x == "ECSALE" or (x, e) == ("TAX", "Tax_Invoice_Specific_Construction_Services") for x, e, _ in rest)


def test_table_constraint_applies_to_one_table():
    key = next(iter(errata.table_constraints()))
    xsd_name, ent, eid = key
    sp = spec.entity(xsd_name, ent, spec.ERRATA)
    b = next(b for b in sp.bindings if b.element is not None and b.element.id == eid)
    assert b.required == errata.table_constraints()[key]


@pytest.mark.parametrize("fmt", FORMATS)
def test_export_with_errata(fmt):
    assert package.schema(fmt, True) == errata.schema(fmt)
    assert xsd.parse_bytes(export.xsd_bytes(fmt, True)) == errata.schema(fmt)


def test_errata_package_is_valid():
    d = package.descriptor(True)
    assert d["name"].endswith("-errata") and "not CICPA's" in d["description"]
    assert list(Package.metadata_validate(d)) == []


def test_cli(tmp_path):
    p = sources.path("example", "SALE")
    r = CliRunner().invoke(app, ["validate", "--errata", "--format", "json", str(p)])
    assert r.exit_code == 1 and json.loads(r.output)["errata"] is True
    r = CliRunner().invoke(app, ["conflicts", "--errata", "GL"])
    assert r.exit_code == 0
    r = CliRunner().invoke(app, ["export", "--errata", "-o", str(tmp_path), "SALE"])
    assert r.exit_code == 0, r.output
    assert json.loads((tmp_path / "datapackage.json").read_text(encoding="utf-8"))["name"].endswith("-errata")
    assert xsd.parse(tmp_path / "xsd" / "SALE.xsd") == errata.schema("SALE")
