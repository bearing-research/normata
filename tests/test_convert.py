import csv
import datetime as dt
import json
from decimal import Decimal

import pytest
import xlsxwriter
from pydantic import ValidationError
from typer.testing import CliRunner

from normata import validate, xmlfile, xsd
from normata.cli import app
from normata.convert import apply, mapping

pytestmark = pytest.mark.usefixtures("official")

# An invented export: a title row, a two-row header with 金额 merged over 借方 and 贷方, the voucher's date and number
# only on its first line, amounts as text with thousands separators on some lines, a 合计 row, a sheet per month.
JOURNAL = [
    # 日期, 凭证号, 摘要, 科目编码, 借方, 贷方
    ("2025-01-03", "记-1", "收到货款", "1002.01", "1,200.50", None),
    (None, None, "收到货款", "1122", None, Decimal("1200.5")),
    ("2025/1/15", "记-2", "支付费用", "6602", Decimal(300), None),
    (None, None, "支付费用", "1002.01", None, Decimal(300)),
]


def _journal(path, rows=JOURNAL, extra=None):
    wb = xlsxwriter.Workbook(str(path))
    for month in ("1月", "2月"):
        ws = wb.add_worksheet(month)
        ws.write(0, 0, "序时账 2025年")
        for c, h in enumerate(["日期", "凭证号", "摘要", "科目编码"]):
            ws.merge_range(1, c, 2, c, h)
        ws.merge_range(1, 4, 1, 5, "金额")
        ws.write(2, 4, "借方")
        ws.write(2, 5, "贷方")
        r = 3
        for row in rows if month == "1月" else rows[:2]:
            for c, v in enumerate(row):
                if v is None:
                    continue
                ws.write_number(r, c, float(v)) if isinstance(v, Decimal) else ws.write(r, c, v)
            r += 1
        ws.write(r, 2, "本月合计")
        for c, v in (extra or {}).items():
            ws.write(r + 1, c, v)
    wb.close()


MAPPING = {
    "format": "GL",
    "tables": [
        {
            "entity": "GL_Details",
            "file": "*序时账*",
            "header_rows": [2, 3],
            "skip": [{"column": "摘要", "pattern": "合计|累计"}],
            "fill_down": ["日期", "凭证号"],
            "elements": {
                "Journal_ID": {"template": "{凭证号}"},
                "Journal_Number": {"column": "凭证号", "pattern": r"-(\d+)$"},
                "GL_Account_Number": {"column": "科目编码", "map": {"1002.01": "100201"}},
                "Fiscal_Year": {"value": "2025"},
                "Accounting_Period": {"column": "日期", "pattern": r"^\d{4}[-/](\d{1,2})"},
                "Effective_Date": "日期",
                "Journal_Line_Number": {"line_number": {"group": ["凭证号"]}},
                "JE_Type_Code": {"value": "记"},
                "JE_Header_Description": "摘要",
                "JE_Line_Description": "摘要",
                "Source_Code": {"value": "GL"},
                "Journal_Summary": "摘要",
                "Bill_Type_Code": {"value": "-"},
                "UOM_Code": {"value": "-"},
                "Attachment_Quantity": {"value": "0"},
                "Functional_Amount": {"debit_credit": {"debit": "金额/借方", "credit": "金额/贷方", "give": "amount"}},
                "Credit_Debit_Indicator": {
                    "debit_credit": {"debit": "金额/借方", "credit": "金额/贷方", "give": "side"}
                },
                "Functional_Currency_Code": {"value": "CNY"},
                "Reporting_Currency_Code": {"value": "CNY"},
                "Local_Currency_Code": {"value": "CNY"},
                "Transaction_Currency_Code": {"value": "CNY"},
                "Posted_User_ID": {"value": "U1"},
                "Journal_Indicator": {"value": "是"},
                "Reversal_Indicator": {"value": "0"},
                "Created_User_ID": {"value": "U1"},
                "Approved_User_ID": {"value": "U2"},
            },
        }
    ],
}


@pytest.fixture
def journal(tmp_path):
    p = tmp_path / "2025序时账.xlsx"
    _journal(p)
    return p


def test_convert_messy_journal(tmp_path, journal):
    m = mapping.Mapping.model_validate(MAPPING)
    res = apply.convert(m, [journal])
    assert res.issues == []
    assert [s.reason for s in res.skipped] == ["摘要: 本月合计", "摘要: 本月合计"]
    assert len(res.rows) == 6
    first, second = res.rows[0][1], res.rows[1][1]
    assert first["Journal_ID"] == "记-1" and second["Journal_ID"] == "记-1"  # filled down
    assert (first["Journal_Line_Number"], second["Journal_Line_Number"]) == ("1", "2")
    assert [v["Journal_Line_Number"] for _, v in res.rows[4:]] == ["1", "2"]  # 2月 counts afresh
    assert first["GL_Account_Number"] == "100201"
    assert first["Functional_Amount"] == "1200.50" and first["Credit_Debit_Indicator"] == "D"
    assert second["Functional_Amount"] == "1200.5" and second["Credit_Debit_Indicator"] == "C"
    assert res.rows[2][1]["Effective_Date"] == "2025-01-15"
    assert res.rows[2][1]["Accounting_Period"] == "1"
    assert first["Journal_Indicator"] == "true"
    assert res.lineage[0] == ("GL_Details", 1, "2025序时账.xlsx/1月!4")
    out = tmp_path / "GL.xml"
    apply.write(res, out)
    r = validate.validate([out])
    assert r.conforms, [f for f in r.findings if f.severity == "error"]


def test_line_numbers_across_sheets(journal):
    m = mapping.Mapping.model_validate(MAPPING)
    numbering = m.tables[0].sources()["Journal_Line_Number"].line_number
    assert numbering is not None
    numbering.per_sheet = False
    res = apply.convert(m, [journal])
    assert [v["Journal_Line_Number"] for _, v in res.rows[4:]] == ["3", "4"]


def test_unreadable_cell_named(tmp_path):
    p = tmp_path / "序时账.xlsx"
    _journal(p, rows=[("2025-13-40", "记-1", "x", "1001", "abc", None)])
    res = apply.convert(mapping.Mapping.model_validate(MAPPING), [p])
    refs = {(i.ref, i.element) for i in res.issues}
    assert ("序时账.xlsx/1月!A4", "Effective_Date") in refs
    assert ("序时账.xlsx/1月!4", "Functional_Amount") in refs


def test_missing_column_lists_header(journal):
    m = json.loads(json.dumps(MAPPING))
    m["tables"][0]["elements"]["Journal_Summary"] = "备注"
    with pytest.raises(apply.MappingError, match="no column '备注'.*金额/借方"):
        apply.convert(mapping.Mapping.model_validate(m), [journal])


def test_mapping_refused():
    m = json.loads(json.dumps(MAPPING))
    m["tables"][0]["elements"]["Journal_ID"] = {"column": "a", "value": "b"}
    with pytest.raises(ValidationError):
        mapping.Mapping.model_validate(m)
    m = json.loads(json.dumps(MAPPING))
    m["tables"][0]["elements"]["Nope"] = "摘要"
    with pytest.raises(apply.MappingError, match="no element Nope"):
        apply.convert(mapping.Mapping.model_validate(m), [])


@pytest.mark.parametrize(
    ("base", "cell", "want"),
    [
        ("xs:decimal", "(1,234.50)", "-1234.50"),
        ("xs:decimal", "１２３", "123"),
        ("xs:decimal", Decimal("100.0"), "100"),
        ("xs:date", "2025年3月1日", "2025-03-01"),
        ("xs:date", dt.datetime(2025, 3, 1, 12, 0), "2025-03-01"),
        ("xs:dateTime", "2025/03/01 08:30:00", "2025-03-01T08:30:00"),
        ("xs:time", "8:30", "08:30:00"),
        ("xs:time", "1012", "10:12:00"),  # ADS's HHMM, not 10:01:02
        ("xs:time", "101205", "10:12:05"),
        ("xs:time", "91205", "09:12:05"),
        ("xs:time", "930", "09:30:00"),
        ("xs:time", "120", "01:20:00"),  # HMM with its zero lost, not 12:00
        ("xs:boolean", "否", "false"),
        ("xs:string", Decimal("1001"), "1001"),
        ("xs:string", "  x  ", "x"),
        ("xs:string", "", None),
    ],
)
def test_typed(base, cell, want):
    assert apply.typed(xsd.Field("X", base, True), cell, []) == want


def test_typed_refuses():
    with pytest.raises(ValueError, match="not a number"):
        apply.typed(xsd.Field("X", "xs:decimal", True), "12元", [])
    with pytest.raises(ValueError, match="known format"):
        apply.typed(xsd.Field("X", "xs:date", True), "3/1/25", [])
    assert apply.typed(xsd.Field("X", "xs:date", True), "3/1/25", ["%m/%d/%y"]) == "2025-03-01"


def test_cli(tmp_path, journal):
    mp = tmp_path / "m.json"
    mp.write_text(json.dumps(MAPPING, ensure_ascii=False), encoding="utf-8")
    out, lin = tmp_path / "GL.xml", tmp_path / "lineage.csv"
    r = CliRunner().invoke(app, ["convert", str(mp), str(journal), "-o", str(out), "--lineage", str(lin)])
    assert r.exit_code == 0, r.output
    assert "CONFORMS" in r.output
    assert len(list(xmlfile.read(out)[1])) == 6
    with open(lin, encoding="utf-8") as f:
        assert next(csv.reader(f)) == ["entity", "row", "source"]
    r = CliRunner().invoke(app, ["sheets", str(journal), "--rows", "3"])
    assert "金额" in r.output and "== 1月" in r.output
    r = CliRunner().invoke(app, ["mapping-schema"])
    assert json.loads(r.output)["title"] == "Mapping"


def test_cli_issues_stop_the_write(tmp_path):
    p = tmp_path / "序时账.xlsx"
    _journal(p, rows=[("2025-01-01", "记-1", "x", "1001", "abc", None)])
    mp = tmp_path / "m.json"
    mp.write_text(json.dumps(MAPPING, ensure_ascii=False), encoding="utf-8")
    r = CliRunner().invoke(app, ["convert", str(mp), str(p), "-o", str(tmp_path / "GL.xml")])
    assert r.exit_code == 1
    assert "Functional_Amount" in r.output
    assert not (tmp_path / "GL.xml").exists()


def test_float_cells_keep_their_decimals():
    from normata.convert import workbook

    assert workbook._value(0.1 + 0.2) == Decimal("0.3")
    assert workbook._value(6.123456) == Decimal("6.123456")  # a rate, N..x,6: not cut to 4 places
    assert apply.typed(xsd.Field("X", "xs:string", True), workbook._value(100.00001), []) == "100.00001"
    assert apply.typed(xsd.Field("X", "xs:string", True), workbook._value(1e16), []) == "10000000000000000"


def test_date_formats_with_spaces_and_letters():
    f = xsd.Field("X", "xs:date", True)
    assert apply.typed(f, "1 Mar 2025", ["%d %b %Y"]) == "2025-03-01"
    assert apply.typed(f, "01-OCT-2025", ["%d-%b-%Y"]) == "2025-10-01"
    assert apply.typed(f, "2025-01-03 08:30:00", []) == "2025-01-03"


def test_mapping_checks_regexes_and_header_rows():
    for key, bad in (
        ("skip", [{"column": "摘要", "pattern": "("}]),
        ("header_rows", []),
        ("header_rows", [0]),
    ):
        m = json.loads(json.dumps(MAPPING))
        m["tables"][0][key] = bad
        with pytest.raises(ValidationError):
            mapping.Mapping.model_validate(m)
    m = json.loads(json.dumps(MAPPING))
    m["tables"][0]["elements"]["Journal_Number"] = {"column": "凭证号", "pattern": "("}
    with pytest.raises(ValidationError):
        mapping.Mapping.model_validate(m)


def test_letter_beyond_the_sheet_refused(journal):
    m = json.loads(json.dumps(MAPPING))
    m["tables"][0]["elements"]["Journal_Summary"] = "DR"
    with pytest.raises(apply.MappingError, match="no column 'DR'"):
        apply.convert(mapping.Mapping.model_validate(m), [journal])


def test_pattern_miss_is_an_issue(tmp_path):
    p = tmp_path / "序时账.xlsx"
    _journal(p, rows=[("2025-01-01", "记1", "x", "1001", "5", None)])
    res = apply.convert(mapping.Mapping.model_validate(MAPPING), [p])
    assert {(i.ref, i.element) for i in res.issues} == {
        (f"序时账.xlsx/{m}!B4", "Journal_Number") for m in ("1月", "2月")
    }


def _balances(path, merge=True):
    """An invented balance sheet laid out like an audit tool's account listing: the code in a column with no
    header, 项目 merged over two columns, 期末数 merged over two with its value in the first, the header repeated
    for a second block, subtotal and blank rows, notes under the table."""
    wb = xlsxwriter.Workbook(str(path))
    ws = wb.add_worksheet("账项明细表")
    ws.write(0, 1, "货币资金-账项明细表")
    for top in (2, 6):
        ws.write(top, 1, "科目编码")
        if merge:
            ws.merge_range(top, 2, top, 3, "项目")
            ws.merge_range(top, 5, top, 6, "期末数")
        else:
            ws.write(top, 2, "项目")
            ws.write(top, 3, "项目")
        ws.write(top, 4, "借/贷")
    rows = {3: ("100101", "现金-人民币", None, "借", 6546.6), 7: ("100201", "银行存款-A银行", "6222", "借", 100)}
    for r, (code, name, acct, side, amount) in rows.items():
        ws.write(r, 0, f"取数:[kmbh]={code}")
        ws.write_string(r, 1, code)
        ws.write(r, 2, name)
        if acct:
            ws.write(r, 3, acct)
        ws.write(r, 4, side)
        ws.write_number(r, 5, amount)
    ws.write(4, 1, "现金小计")
    ws.write(9, 1, "审计说明：")
    wb.close()


BALANCES = {
    "format": "BAS",
    "tables": [
        {
            "entity": "BAS_Chart_Of_Accounts",
            "header_rows": [3],
            "skip": [{"column": "科目编码", "pattern": r"^(?!\d+$)"}],
            "elements": {
                "GL_Account_Number": "科目编码",
                "GL_Account_Name": "项目",
                "Balance_Debit_Or_Credit": {"column": "借/贷", "map": {"借": "D", "贷": "C"}},
                "GL_Account_Description": "期末数",
            },
        }
    ],
}


def test_header_merged_across_columns_wants_a_letter(tmp_path):
    p = tmp_path / "底稿.xlsx"
    _balances(p)
    with pytest.raises(apply.MappingError, match="'项目' is one cell merged over columns C, D; name the column"):
        apply.convert(mapping.Mapping.model_validate(BALANCES), [p])
    m = json.loads(json.dumps(BALANCES))
    m["tables"][0]["elements"].update(GL_Account_Name="C", GL_Account_Description="F")
    res = apply.convert(mapping.Mapping.model_validate(m), [p])
    assert res.issues == []
    assert [(v["GL_Account_Number"], v["GL_Account_Name"], v["GL_Account_Description"]) for _, v in res.rows] == [
        ("100101", "现金-人民币", "6546.6"),
        ("100201", "银行存款-A银行", "100"),
    ]
    assert [s.ref for s in res.skipped] == [
        "底稿.xlsx/账项明细表!5",
        "底稿.xlsx/账项明细表!7",
        "底稿.xlsx/账项明细表!10",
    ]


def test_equal_headers_in_separate_cells_stay_ambiguous(tmp_path):
    p = tmp_path / "底稿.xlsx"
    _balances(p, merge=False)
    m = json.loads(json.dumps(BALANCES))
    del m["tables"][0]["elements"]["GL_Account_Description"]
    with pytest.raises(apply.MappingError, match="header '项目' is in columns C, D$"):
        apply.convert(mapping.Mapping.model_validate(m), [p])


def test_skipped_row_does_not_fill_down(tmp_path):
    p = tmp_path / "序时账.xlsx"
    wb = xlsxwriter.Workbook(str(p))
    ws = wb.add_worksheet("1月")
    for c, h in enumerate(["科目编码", "摘要"]):
        ws.write(0, c, h)
    ws.write_string(1, 0, "1001")
    ws.write(1, 1, "a")
    ws.write(2, 0, "现金小计")
    ws.write(3, 1, "b")  # 科目编码 blank: takes 1001, not the subtotal
    wb.close()
    m = {
        "format": "BAS",
        "tables": [
            {
                "entity": "BAS_Chart_Of_Accounts",
                "fill_down": ["科目编码"],
                "skip": [{"column": "科目编码", "pattern": "小计"}],
                "elements": {"GL_Account_Number": "科目编码", "GL_Account_Name": "摘要"},
            }
        ],
    }
    res = apply.convert(mapping.Mapping.model_validate(m), [p])
    assert [(v["GL_Account_Number"], v["GL_Account_Name"]) for _, v in res.rows] == [("1001", "a"), ("1001", "b")]


def test_pattern_with_an_empty_first_group_is_an_issue(tmp_path):
    p = tmp_path / "序时账.xlsx"
    _journal(p, rows=[("2025-01-01", "记-1", "x", "1001", "5", None)])
    m = json.loads(json.dumps(MAPPING))
    m["tables"][0]["elements"]["Journal_Number"] = {"column": "凭证号", "pattern": r"^(\d+)?-"}
    res = apply.convert(mapping.Mapping.model_validate(m), [p])
    assert ("序时账.xlsx/1月!B4", "Journal_Number") in {(i.ref, i.element) for i in res.issues}
