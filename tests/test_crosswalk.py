import json

import pytest
from typer.testing import CliRunner

from normata import crosswalk
from normata.cli import app


def test_ads_gl_is_sound():
    assert crosswalk.check("ads-gl") == []
    rows = crosswalk.rows("ads-gl")
    by_table = {}
    for r in rows:
        by_table.setdefault(r.table, []).append(r)
    assert {t: len(v) for t, v in by_table.items()} == {
        "GL_Detail": 31,
        "Trial_Balance": 19,
        "Chart_Of_Accounts": 13,
        "Source_Listing": 6,
    }
    for v in by_table.values():
        assert [r.position for r in v] == list(range(1, len(v) + 1))
    # level 1 fields of the journal all have a CICPA counterpart
    assert all(r.cicpa for r in by_table["GL_Detail"] if r.level == 1)
    assert {r.name for r in rows if r.relation == "none"} == {"Last_Modified_By", "Last_Modified_Date"}


def test_no_prose_kept():
    text = json.dumps(crosswalk.load("ads-gl"), ensure_ascii=False)
    assert "Identifier that is unique" not in text
    assert all(len(r.note) < 250 for r in crosswalk.rows("ads-gl"))


def test_check_finds_problems(monkeypatch):
    bad = json.loads(json.dumps(crosswalk.load("ads-gl")))
    f = bad["tables"][0]["fields"]
    f[0]["cicpa"] = [["gl.gl_details", "No_Such_Field"]]
    f[1]["relation"] = "close"
    f[2]["relation"] = "none"
    monkeypatch.setattr(crosswalk, "load", lambda name: bad)
    problems = crosswalk.check("ads-gl")
    assert problems == [
        "GL_Detail.Journal_ID: no CICPA field gl.gl_details.No_Such_Field",
        "GL_Detail.Journal_ID_Line_Number: unknown relation 'close'",
        "GL_Detail.JE_Header_Description: relation none with 1 CICPA fields",
    ]


def test_unmapped():
    left = crosswalk.unmapped("ads-gl")
    assert ("gl.gl_details", "Journal_Number") in left
    assert ("gl.gl_details", "Journal_ID") not in left
    assert {r for r, _ in left} <= {"gl.gl_details", "gl.gl_trial_balance", "bas.bas_chart_of_accounts", "gl.gl_source"}


def test_unknown_crosswalk():
    with pytest.raises(crosswalk.CrosswalkError, match="no crosswalk"):
        crosswalk.load("ads-p2p")


def test_cli():
    runner = CliRunner()
    r = runner.invoke(app, ["crosswalk", "ads-gl"])
    assert r.exit_code == 0, r.output
    lines = r.output.splitlines()
    assert lines[0].startswith("table\tposition")
    assert "GL_Detail\t2\tJournal_ID_Line_Number\t1\trenamed\tgl.gl_details.Journal_Line_Number\t" in lines
    r = runner.invoke(app, ["crosswalk", "ads-gl", "--unmapped"])
    assert r.exit_code == 0 and "gl.gl_details\tJournal_Number" in r.output.splitlines()
    assert runner.invoke(app, ["crosswalk", "nope"]).exit_code == 2
