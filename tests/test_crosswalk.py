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


USERS = """\
User_ID|User_Active_Status|User_Active_Modified_Date|First_Name|Last_Name|Title|Department|Role_Responsibility
U1|Active|20260105|Ming|Li|Accountant|Finance|AP clerk
U2|Inactive|20260301|Hua|Wang|Manager|Finance|Controller
"""

TAX = """\
Regulator_Code|Regulator_Country|Regulator_Region|Regulator_Name|Regulator_Role|Regulator_Default_Payable_GL_Account_Number|Regulator_Default_Accrual_GL_Account_Number|Regulator_Default_Expense_GL_Account_Number|Regulator_Identifier|Regulator_Reporting_Organization|Regulator_Active_Flag
T1|CHN|31|Tax office|Local|2221|2241|6403|91310000X|HQ|true
"""


def test_ads_base():
    rows = crosswalk.rows("ads-base")
    assert [(t, sum(r.table == t for r in rows)) for t in dict.fromkeys(r.table for r in rows)] == [
        ("User_Listing", 8),
        ("Business_Unit_Listing", 7),
        ("Segment0X_Listing", 2),
        ("Tax_Table", 11),
    ]
    assert {r for row in rows for r, _ in row.cicpa} == {
        "bas.bas_user",
        "bas.bas_business_segment",
        "bas.bas_business_segment_hierarchy",
        "bas.bas_customized_account_value",
        "bas.bas_tax_regulatory",
    }
    # every field of the tax table has a CICPA field of its own
    assert all(r.relation in ("same", "renamed") for r in rows if r.table == "Tax_Table")
    src = crosswalk.load("ads-base")["source"]
    assert src["version"] == "July 2015" and "XBRL Japan" in src["translation"]
    maps, notes = crosswalk.mappings("ads-base")
    assert sorted(maps) == ["BAS"] and notes == []
    assert sorted(t["entity"] for t in maps["BAS"]["tables"]) == [
        "BAS_Business_Segment",
        "BAS_Tax_Regulatory",
        "BAS_User",
    ]


@pytest.mark.usefixtures("official")
def test_ads_base_files_convert(tmp_path):
    """ADS's Active and Inactive become CICPA's booleans; the tax table fills every column it has."""
    from normata.convert import apply, mapping

    maps, _ = crosswalk.mappings("ads-base")
    (tmp_path / "User_Listing.txt").write_text(USERS, encoding="utf-8")
    (tmp_path / "Tax_Table_20261231.txt").write_text(TAX, encoding="utf-8")
    res = apply.convert(
        mapping.Mapping.model_validate(maps["BAS"]),
        [tmp_path / "User_Listing.txt", tmp_path / "Tax_Table_20261231.txt"],
    )
    assert res.issues == []
    users = [v for e, v in res.rows if e == "BAS_User"]
    assert [(u["User_ID"], u["User_Active_Status"], u["User_Status_Modified_Date"]) for u in users] == [
        ("U1", "true", "2026-01-05"),
        ("U2", "false", "2026-03-01"),
    ]
    (tax,) = [v for e, v in res.rows if e == "BAS_Tax_Regulatory"]
    assert (tax["Regulator_ID"], tax["Regulator_Payable_Account_Number"], tax["Regulator_Active_Flag"]) == (
        "91310000X",
        "2221",
        "true",
    )


def test_ads_subledgers():
    inv, fa = crosswalk.rows("ads-inventory"), crosswalk.rows("ads-fa")
    assert (len(inv), len({r.table for r in inv})) == (174, 8)
    assert (len(fa), len({r.table for r in fa})) == (117, 4)
    assert {r for row in inv for r, _ in row.cicpa} == {
        "inventory.inv_location",
        "inventory.inv_product",
        "inventory.inv_on_hand",
        "inventory.inv_transaction",
        "inventory.inv_physical_inventory",
    }
    assert {r for row in fa for r, _ in row.cicpa} == {
        "ppe.ppe_master",
        "ppe.ppe_addition",
        "ppe.ppe_removal",
        "ppe.ppe_depreciation",
    }
    # fields numbered 9.5 and 15.5 keep their place, and the note gives the printed number
    (half,) = [r for r in inv if r.name == "Source_Ledger_Transaction_Associated_Order_ID"]
    assert half.position == 10 and "printed as field 9.5" in half.note
    # the serial and lot detail tables, and material costs, have no CICPA table of their own: no convert table
    maps, _ = crosswalk.mappings("ads-inventory")
    assert sorted(maps) == ["INVENTORY"]
    files = sorted(t["file"] for t in maps["INVENTORY"]["tables"])
    assert files == [
        "Inventory_Location_Master_File_[0-9]*",
        "Inventory_On-Hand_File_[0-9]*",
        "Inventory_Product_Master_File_[0-9]*",
        "Inventory_Transaction_File_[0-9]*",
        "Physical_Inventory_File_[0-9]*",
    ]
    maps, _ = crosswalk.mappings("ads-fa")
    (master,) = [t for t in maps["PPE"]["tables"] if t["entity"] == "PPE_Master"]
    assert master["elements"]["PPE_ID"] == "Fixed_Asset_ID"
    assert "Serial_Number" not in master["elements"]  # a flag in ADS, a number in CICPA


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
        crosswalk.load("ads-ppe")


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


def test_mappings_from_a_crosswalk():
    maps, notes = crosswalk.mappings("ads-o2c")
    assert sorted(maps) == ["BAS", "RECEIVABLE", "SALE"]
    (orders,) = [t for t in maps["SALE"]["tables"] if t["entity"] == "Sales_Order"]
    assert orders["file"] == "Sales_Orders_[0-9]*" and orders["optional"]
    assert orders["elements"]["Sales_Order_Number"] == "Sales_Order_Document_ID"
    assert orders["elements"]["Customer_ID"] == "Customer_Account_ID"
    # partial matches are left to a person
    assert "Business_Segment_X" not in orders["elements"]
    # two ADS fields for one CICPA element: the first is kept, the other noted
    assert any(n.startswith("Open_Accounts_Receivable.Amount_Currency:") for n in notes)


GL_DETAIL = """\
Journal_ID|Journal_ID_Line_Number|JE_Header_Description|Effective_Date|Fiscal_Year|Period|GL_Account_Number|Amount|Amount_Credit_Debit_Indicator|Amount_Currency
J1|1|Sale|2026-01-05|2026|M1|1001|100.00|D|CNY
J1|2|Sale|2026-01-05|2026|M1|6001|100.00|C|CNY
"""


@pytest.mark.usefixtures("official")
def test_ads_flat_file_converts(tmp_path):
    out = tmp_path / "maps"
    r = CliRunner().invoke(app, ["crosswalk", "ads-gl", "--mapping", str(out)])
    assert r.exit_code == 0, r.output
    assert sorted(p.name for p in out.iterdir()) == ["ads-gl-BAS.json", "ads-gl-GL.json"]
    # a pipe-delimited .txt file, as the ADS flat files are; the mapping is used as written
    gl = tmp_path / "GL_Detail_20260101_20261231.txt"
    gl.write_text(GL_DETAIL, encoding="utf-8")
    from normata.convert import apply, mapping

    res = apply.convert(mapping.load(out / "ads-gl-GL.json"), [gl])
    assert res.issues == []
    # the trial balance has no file, and the journal lacks some ADS fields: both said, neither fatal
    assert "GL_Trial_Balance: no file matches 'Trial_Balance_[0-9]*'; left out" in res.notes
    assert any(n.startswith("GL_Details.Created_User_ID: no column 'Entered_By'") for n in res.notes)
    rows = [v for e, v in res.rows if e == "GL_Details"]
    assert [(v["Journal_ID"], v["Journal_Line_Number"], v["Functional_Amount"]) for v in rows] == [
        ("J1", "1", "100"),
        ("J1", "2", "100"),
    ]


@pytest.mark.usefixtures("official")
def test_no_file_for_any_table_is_refused(tmp_path):
    from normata.convert import apply, mapping

    maps, _ = crosswalk.mappings("ads-gl")
    other = tmp_path / "Something_Else.txt"
    other.write_text("a|b\n1|2\n", encoding="utf-8")
    with pytest.raises(apply.MappingError, match="no table"):
        apply.convert(mapping.Mapping.model_validate(maps["GL"]), [other])


def test_file_patterns_do_not_overlap():
    import fnmatch

    for name in crosswalk.NAMES:
        tables = crosswalk.load(name)["tables"]
        files = {
            t["name"]: t["name"] + ("_20260101_20261231.txt" if "YYYYMMDD" in t["file"] else ".txt") for t in tables
        }
        for t in tables:
            pattern = crosswalk._file_pattern(t)
            assert [n for n, f in files.items() if fnmatch.fnmatch(f, pattern)] == [t["name"]]
