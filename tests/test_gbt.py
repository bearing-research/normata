import importlib.util
from pathlib import Path

import pytest
from lxml import etree
from typer.testing import CliRunner

from normata import gbt, sources
from normata.cli import app

PART = gbt.Part("t", "GB/T 0.0—2000", "测试", "urn:test", "银行")

# Made-up pages as pdfplumber reads the standards: chapter 4's elements, Annex A's schemas (each line of a tag's
# letters above a line of its punctuation; a wrapped tag; a reference written with the schema's prefix, read without
# its colon) and Annex B's example (each element's name twice around a value, above the value's ASCII characters).
TEXT = """\
@@PAGE 1
目 次
4 2 数据元素细目 ……… 2
@@PAGE 3
4.2 数据元素细目
标识符
:010101
名称 编号
:
说明 账户的编号,表示一段不会被保留的说明
:
表示
:C..10
注释
:
2
GB/T245894—2011
.
标识符
:010102
名称 标志
:
说明 是否有效
:
表示
:C1
注释 赋值为 或
: "0" "1"
标识符
:010103
名称 余额
:
说明 账户余额
:
表示
:D20.2
注释
:
5 接口文件的输出
附 录 A
资料性附录
A1 标准元素类型类XML大纲 Schema
. ( )
xmlversion="1.0"encoding="UTF-8"
<? ?>
xsschemaxmlnsxs="http www.w3.org2001XMLSchema"xmlns 银行
< : : :// / / :
="urn test"
:
xmlns="urn test"
:
targetNamespace="urn test"elementFormDefault="qualified"attributeFormDefault="unqualified"
:
>
xsattributename="locID"
< : >
xsannotation
< : >
xsdocumentation 数据标识符 xsdocumentation
< : > </ : >
xsannotation
</ : >
xssimpleType
< : >
xsrestrictionbase="xsstring"
< : : />
xssimpleType
</ : >
xsattribute
</ : >
xssimpleTypename="编号类型"
< : >
xsrestrictionbase="xsstring"
< : : >
xsmaxLengthvalue="10"
< : />
xsrestriction
</ : >
xssimpleType
</ : >
xssimpleTypename="标志类型"
< : >
xsrestrictionbase="xsstring"
< : : >
xsenumerationvalue="0"
< : />
xsenumerationvalue="1"
< : />
xsrestriction
</ : >
xssimpleType
</ : >
xssimpleTypename="余额类型"
< : >
xsrestrictionbase="xsdouble"
< : : />
xssimpleType
</ : >
xsschema
</ : >
A2 测试类XML大纲 Schema
. ( )
xmlversion="1.0"encoding="UTF-8"
<? ?>
xsschemaxmlnsxs="http www.w3.org2001XMLSchema"xmlns 银行
< : : :// / / :
targetNamespace="urn test"elementFormDefault="qualified"attributeFormDefault="unqualified"
:
>
xsincludeschemaLocation="标准数据元素类型.xsd"
< : />
xselementname="测试"
< : >
xscomplexType
< : >
xssequence
< : >
xselementref="账户"minOccurs="0"maxOccurs=
< :
"unbounded"
/>
xssequence
</ : >
xsattributeref="locID"use="optional"fixed="S01"
< : />
xscomplexType
</ : >
xselement
</ : >
xselementname="账户"
< : >
xscomplexType
< : >
xssequence
< : >
xselementname="编号"
< : >
xscomplexType
< : >
xssimpleContent
< : >
xsextensionbase="银行 编号类型"
< : : >
xsattributeref="银行locID"use="optional"fixed="010101"
< : : />
xsextension
</ : >
xssimpleContent
</ : >
xscomplexType
</ : >
xselement
</ : >
xselementname="标志"minOccurs="0"
< : >
xscomplexType
< : >
xssimpleContent
< : >
xsextensionbase="标志类型"
< : >
xsattributeref="locID"use="optional"fixed="010102"
< : />
xsextension
</ : >
xssimpleContent
</ : >
xscomplexType
</ : >
xselement
</ : >
xselementname="账户余额"
< : >
xscomplexType
< : >
xssimpleContent
< : >
xsextensionbase="余额类型"
< : >
xsattributeref="locID"use="optional"fixed="010103"
< : />
xsextension
</ : >
xssimpleContent
</ : >
xscomplexType
</ : >
xselement
</ : >
xssequence
</ : >
xsattributeref="locID"use="optional"fixed="T0101"
< : />
xscomplexType
</ : >
xselement
</ : >
xsschema
</ : >
附 录 B
资料性附录
B1 测试类XML实例
.
xmlversion="1.0"encoding="UTF-8"
<? ?>
测试
<
xmlns="urn test"xmlnsxsi="http www.w3.org2001XMLSchema-instance"
: :// / / >
账户
< >
编号 编号
< >A001</ >
标志 标志
< >1</ >
账户余额 账户余额
< >12.50</ >
账户
</ >
账户
< >
编号 一号 编号
< >A</ >
账户余额 账户余额
< >0</ >
账户
</ >
测试
</ >
"""


@pytest.fixture
def made_up(monkeypatch):
    """The made-up part's formats, types and elements, and its notes; the part is known to gbt while the test runs."""
    monkeypatch.setitem(gbt.PARTS, "t", PART)
    p, notes = gbt.part_from_text(TEXT, PART)
    return p, notes


def test_rebuilds_annex_a(made_up):
    schemas = gbt.annex_schemas(TEXT, PART)
    assert set(schemas) == {gbt.TYPES_FILE, "测试"}
    p, notes = made_up
    assert p["types"] == {
        "编号类型": {"base": "xs:string", "maxLength": 10},
        "标志类型": {"base": "xs:string", "enumeration": ["0", "1"]},
        "余额类型": {"base": "xs:double"},
    }
    tree = p["formats"]["测试"]
    assert tree["name"] == "测试" and tree["locID"] == "S01"
    (acct,) = tree["children"]
    # the wrapped tag kept its maxOccurs; the reference written 银行locID and the type 银行 编号类型 lost the prefix
    assert acct == {
        "name": "账户",
        "global": True,
        "locID": "T0101",
        "minOccurs": 0,
        "maxOccurs": "unbounded",
        "children": [
            {"name": "编号", "locID": "010101", "type": "编号类型"},
            {"name": "标志", "locID": "010102", "minOccurs": 0, "type": "标志类型"},
            {"name": "账户余额", "locID": "010103", "type": "余额类型"},
        ],
    }
    # chapter 4: names and 表示 only, across a page break; the prose is not kept
    assert p["elements"] == {
        "010101": {"zh": "编号", "repr": "C..10"},
        "010102": {"zh": "标志", "repr": "C1"},
        "010103": {"zh": "余额", "repr": "D20.2"},
    }
    assert "一段" not in str(p)
    assert notes == ["GB/T 0.0—2000 测试: 010103 is 账户余额 in Annex A, 余额 in chapter 4"]


def test_written_schema_states_annex_a_and_accepts_annex_b(made_up, monkeypatch):
    p, _ = made_up
    pkg = gbt.make({"t": p})
    monkeypatch.setattr(gbt, "package", lambda: pkg)
    official = gbt.annex_schemas(TEXT, PART)["测试"]
    written = gbt.xsd("t", "测试")
    assert gbt.facts(written) == gbt.facts(official)
    (doc,) = gbt.annex_examples(TEXT, PART).values()
    # a value with Chinese and ASCII characters loses their order (一号 then A)
    assert [e.text for e in doc.iter("{urn:test}编号")] == ["A001", "一号A"]
    assert etree.XMLSchema(written).validate(doc)
    assert etree.XMLSchema(official).validate(doc)
    # as in Annex A, a file may hold one table alone
    one = etree.fromstring(etree.tostring(doc[0], encoding="utf-8"))
    assert etree.XMLSchema(written).validate(one)


def test_package_resources(made_up):
    p, _ = made_up
    (r,) = gbt.make({"t": p})["resources"]
    assert r["name"] == "gbtt.t0101" and r["title"] == "账户" and r["gbt:paths"] == [["测试", "测试", "账户"]]
    assert r["schema"]["fields"] == [
        {
            "name": "编号",
            "type": "string",
            "constraints": {"required": True, "maxLength": 10},
            "gbt:id": "010101",
            "gbt:type": "编号类型",
            "gbt:repr": "C..10",
        },
        {
            "name": "标志",
            "type": "string",
            "constraints": {"enum": ["0", "1"]},
            "gbt:id": "010102",
            "gbt:type": "标志类型",
            "gbt:repr": "C1",
        },
        {
            "name": "账户余额",
            "type": "number",
            "constraints": {"required": True},
            "gbt:id": "010103",
            "gbt:type": "余额类型",
            "gbt:repr": "D20.2",
        },
    ]


def test_unknown_tag_and_unclosed_schema_refused():
    with pytest.raises(gbt.GbtError, match="unknown schema tag"):
        gbt.annex_schemas(TEXT.replace("xssimpleContent", "xsfancyContent", 1), PART)
    broken = TEXT.replace('xsattributeref="locID"use="optional"fixed="T0101"\n< : />\nxscomplexType\n</ : >\n', "")
    with pytest.raises(gbt.GbtError, match="closes"):
        gbt.annex_schemas(broken, PART)


# --- the shipped list -------------------------------------------------------------------------------------------------


def _minimal(node: dict, types: dict, ns: str, parent=None):
    """The smallest file a format's tree allows: required elements only, each leaf a value its type accepts."""
    tag = f"{{{ns}}}{node['name']}"
    e = etree.Element(tag) if parent is None else etree.SubElement(parent, tag)
    if "children" in node:
        for c in node["children"]:
            if c.get("minOccurs", 1) != 0:
                _minimal(c, types, ns, e)
    else:
        t = types[node["type"]]
        if "enumeration" in t:
            e.text = t["enumeration"][0]
        elif t["base"] in ("xs:double", "xs:int", "xs:short"):
            e.text = "1"
        else:
            e.text = "x" * t.get("length", 1)
    return e


@pytest.fixture
def minimal(tmp_path):
    """Write the minimal file of a shipped part's output file; returns its path."""

    def write(key: str, fmt: str, change=None) -> Path:
        p = gbt.package()["gbt:parts"][key]
        root = _minimal(p["formats"][fmt], p["types"], gbt.PARTS[key].namespace)
        if change:
            change(root)
        path = tmp_path / f"{key}-{fmt}.xml"
        etree.ElementTree(root).write(str(path), xml_declaration=True, encoding="UTF-8")
        return path

    return write


def test_shipped_list():
    pkg = gbt.package()
    assert list(pkg["gbt:parts"]) == ["24589.2", "24589.4"]
    assert gbt.formats("24589.2") == ["公共档案", "总账", "资产", "工资"]
    assert len(gbt.formats("24589.4")) == 11
    assert len(pkg["resources"]) == 96
    names = [r["name"] for r in pkg["resources"]]
    assert len(names) == len(set(names))
    # no prose: chapter 4 gives names and 表示 only
    assert all(set(e) == {"zh", "repr"} for p in pkg["gbt:parts"].values() for e in p["elements"].values())


@pytest.mark.parametrize("key", list(gbt.PARTS))
def test_every_written_schema_compiles_and_takes_a_minimal_file(key, minimal):
    for fmt in gbt.formats(key):
        etree.XMLSchema(gbt.xsd(key, fmt))
        assert gbt.validate(minimal(key, fmt))[2] == [], fmt


def test_validate_findings(minimal):
    ns = gbt.PARTS["24589.2"].namespace

    def drop_first_leaf(root):
        ledger = root.find(f"{{{ns}}}电子账簿")
        ledger.remove(ledger[0])

    key, fmt, found = gbt.validate(minimal("24589.2", "公共档案", drop_first_leaf))
    assert (key, fmt) == ("24589.2", "公共档案")
    assert len(found) == 1 and "电子账簿名称" in found[0].message and "Expected" in found[0].message

    def too_long(root):
        root.find(f"{{{ns}}}电子账簿/{{{ns}}}电子账簿编号").text = "9" * 61

    (f,) = gbt.validate(minimal("24589.2", "公共档案", too_long))[2]
    assert "maxLength" in f.message


def test_validate_refuses_other_files(tmp_path):
    p = tmp_path / "x.xml"
    p.write_text('<a xmlns="urn:other"/>', encoding="utf-8")
    with pytest.raises(gbt.GbtError, match="not that of GB/T 24589"):
        gbt.validate(p)
    p.write_text(f'<不存在 xmlns="{gbt.PARTS["24589.4"].namespace}"/>', encoding="utf-8")
    with pytest.raises(gbt.GbtError, match="no output file"):
        gbt.validate(p)
    p.write_text("<a>", encoding="utf-8")
    with pytest.raises(gbt.GbtError, match="not well-formed"):
        gbt.validate(p)


def test_cli(minimal, tmp_path):
    good = minimal("24589.4", "总账")
    r = CliRunner().invoke(app, ["gbt", "validate", str(good)])
    assert r.exit_code == 0 and "GB/T 24589.4—2011 总账: conforms" in r.output
    ns = gbt.PARTS["24589.4"].namespace
    bad = minimal("24589.4", "总账", lambda root: root.append(etree.Element(f"{{{ns}}}多余")))
    r = CliRunner().invoke(app, ["gbt", "validate", str(good), str(bad)])
    assert r.exit_code == 1 and "1 findings" in r.output
    r = CliRunner().invoke(app, ["gbt", "xsd", "-o", str(tmp_path / "xsd")])
    assert r.exit_code == 0 and "15 schemas" in r.output
    assert (tmp_path / "xsd" / "GBT24589.2" / "总账.xsd").exists()
    assert CliRunner().invoke(app, ["gbt", "build"]).exit_code == 2


def _gbt_pdfs() -> bool:
    try:
        return all(sources.path("gbt", k) for k in gbt.PARTS)
    except sources.SourceError:
        return False


@pytest.mark.skipif(
    importlib.util.find_spec("pdfplumber") is None or not _gbt_pdfs(),
    reason="needs pdfplumber and the GB/T PDFs in the cache (normata fetch --kind gbt)",
)
def test_rebuild_matches_shipped():
    """The shipped list is what the PDFs give, its schemas state Annex A's facts and accept Annex B's 15 examples."""
    r = CliRunner().invoke(app, ["gbt", "build", "--check"])
    assert r.exit_code == 0, r.output
    assert "15 of Annex B's examples accepted" in r.output


def test_other_namespace_refused(made_up):
    other = gbt.Part("t", PART.standard, PART.title, "urn:other", PART.prefix)
    with pytest.raises(gbt.GbtError, match="namespace"):
        gbt.annex_schemas(TEXT, other)
    with pytest.raises(gbt.GbtError, match="namespace"):
        gbt.annex_examples(TEXT, other)


def test_table_with_a_nested_group():
    leaf = {"name": "编号", "locID": "010101", "type": "编号类型"}
    group = {"name": "保证人", "locID": "G01", "children": [{"name": "名称", "locID": "010102", "type": "名称类型"}]}
    root = {"name": "根", "children": [{"name": "合同", "locID": "R01", "children": [leaf, group]}]}
    assert [(path, n["locID"]) for path, n in gbt._records(root)] == [
        (("根", "合同"), "R01"),
        (("根", "合同", "保证人"), "G01"),
    ]


def test_chapter_4_representation_must_be_one():
    text = TEXT.replace(":C..10", ":长度不定")
    with pytest.raises(gbt.GbtError, match="not a representation"):
        gbt.text_elements(text, PART)
