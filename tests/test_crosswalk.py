import json

import pytest
from typer.testing import CliRunner

from normata import crosswalk
from normata.cli import app


@pytest.mark.parametrize("name", crosswalk.NAMES)
def test_every_crosswalk_is_sound(name):
    assert crosswalk.check(name) == []
    rows = crosswalk.rows(name)
    for table in {r.table for r in rows}:
        assert [r.position for r in rows if r.table == table] == list(range(1, sum(r.table == table for r in rows) + 1))
    assert all(len(r.note) < 250 for r in rows)


def test_ads_o2c_and_p2p():
    o2c, p2p = crosswalk.rows("ads-o2c"), crosswalk.rows("ads-p2p")
    assert (len(o2c), len({r.table for r in o2c})) == (379, 14)
    assert (len(p2p), len({r.table for r in p2p})) == (365, 14)
    # level 1 fields without a CICPA counterpart: reporting-currency invoice amounts and the adjustment-type lists
    for rows, kind in ((o2c, "AR"), (p2p, "AP")):
        assert {r.name for r in rows if r.level == 1 and r.relation == "none"} == {
            "Invoice_Amount_Reporting",
            "Invoice_Reporting_Currency",
            "Invoice_Line_Amount_Reporting",
            "Invoice_Line_Reporting_Currency",
            f"{kind}_Adjustment_Type",
            f"{kind}_Adjustment_Type_Description",
        }
    # the ADS prints Receipt_Amount_Local twice; the second is its currency
    twice = [r for r in p2p if r.table == "Goods_Received" and r.name == "Receipt_Amount_Local"]
    assert [(r.type, r.cicpa) for r in twice] == [
        ("NUMERIC", (("purchase.purchase_materials_received", "Receipt_Transaction_Amount"),)),
        ("TEXT", (("purchase.purchase_materials_received", "Receipt_Transaction_Currency_Code"),)),
    ]


def test_ads_gl():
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
        crosswalk.load("ads-inventory")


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
