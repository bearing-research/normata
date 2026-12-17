import json

import pytest
from typer.testing import CliRunner

from normata import sources
from normata.cli import app

runner = CliRunner()
pytestmark = pytest.mark.usefixtures("official")


def test_validate_ok():
    r = runner.invoke(app, ["validate", str(sources.path("example", "BANK"))])
    assert r.exit_code == 0, r.output
    assert r.output.startswith("CONFORMS")


def test_validate_json_and_failure(example):
    p = example("GL")
    p.write_text(p.read_text(encoding="utf-8").replace("<Fiscal_Year>2021</Fiscal_Year>", "", 1), encoding="utf-8")
    r = runner.invoke(app, ["validate", "--format", "json", str(p)])
    assert r.exit_code == 1
    data = json.loads(r.output)
    assert data["conforms"] is False
    assert data["findings"][0]["code"] == "missing"


def test_validate_policy(example):
    p = example("GL")
    p.write_text(p.read_text(encoding="utf-8").replace("<Fiscal_Year>2021</Fiscal_Year>", "", 1), encoding="utf-8")
    r = runner.invoke(app, ["validate", "--no-lxml", "--set", "missing=warning", "--format", "json", str(p)])
    assert r.exit_code == 0, r.output
    data = json.loads(r.output)
    assert data["policy"] == {"decides": "xsd", "overrides": {"missing": "warning"}}
    assert data["findings"][0]["basis"] == "xsd" and data["findings"][0]["severity"] == "warning"
    r = runner.invoke(app, ["validate", "--decides", "neither", str(p)])
    assert r.exit_code == 2 and "decides must be" in r.output


def test_validate_no_file(tmp_path):
    r = runner.invoke(app, ["validate", str(tmp_path / "nope.xml")])
    assert r.exit_code == 2


def test_conflicts():
    r = runner.invoke(app, ["conflicts", "SALE", "--format", "csv"])
    assert r.exit_code == 0
    assert "Payment_Time" in r.output


def test_show():
    r = runner.invoke(app, ["show", "010107001"])
    assert "GL_Account_Number" in r.output
    r = runner.invoke(app, ["show", "GL_Trial_Balance"])
    assert "Fiscal_Year: xs:string[length=4]" in r.output


def test_fetch_already_complete():
    r = runner.invoke(app, ["fetch"])
    assert r.exit_code == 0
    assert "complete" in r.output
