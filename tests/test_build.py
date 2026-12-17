import shutil

import pytest
from typer.testing import CliRunner

from normata import build, sources
from normata.cli import app

# Made-up pages in the layout pdftotext -layout gives the standards: an element in chapter 6, a table in chapter 7
# and its key table, where a long name and a long referred-to table wrap around their row's line.
TEXT = """\
6.1 用户 BAS_User
标识符：010104001
中文名称：用户 ID
英文名称：User_ID
说明：一段说明文字，
       不会被保留。
数据类型：字符型
表示：C..50
约束条件：必选
数据来源：被审计单位
                                                                        T/CICPA 0101—2023
                                         12
                     表 1   用户表数据结构
 表编号             数据表名                数据元标识符                           数据元名称
                                        010104001           用户 ID
                                        010104002           很长很长的一个数据元名称编号
                     表 2   用户表标识
 编号             数据元名称                   标识               引用数据元                 引用表
      1          用户 ID                  主键                 无                    无
            很长很长的一个数据元                                                资金及借款-银行存款余
      2                                  外键          银行存款余额调节 ID
               名称编号                                                           额调节
      3          制单人 ID                 外键                用户 ID               公共基础-用户

附 录 A
"""


def test_parse_reads_past_prose_and_joins_wrapped_cells():
    p = build.parse(TEXT)
    assert p.elements == [
        {
            "id": "010104001",
            "zh": "用户 ID",
            "en": "User_ID",
            "type": "字符型",
            "repr": "C..50",
            "constraint": "必选",
            "source": "被审计单位",
        }
    ]
    (t,) = p.tables
    assert t["caption"] == "用户表" and t["ids"] == ["010104001", "010104002"]
    assert [(k["n"], k["zh"], k["kind"], k["ref_el"], k["ref_table"]) for k in t["keys"]] == [
        (1, "用户ID", "主键", "无", "无"),
        (2, "很长很长的一个数据元名称编号", "外键", "银行存款余额调节ID", "资金及借款-银行存款余额调节"),
        (3, "制单人ID", "外键", "用户ID", "公共基础-用户"),
    ]


def test_parse_refuses_a_lost_key_row():
    text = TEXT.replace("      3          制单人 ID", "      4          制单人 ID")
    with pytest.raises(build.BuildError, match="not numbered"):
        build.parse(text)


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs poppler's pdftotext")
def test_rebuild_matches_shipped(official):
    """The element list in the package is what the standards' PDFs and the XSDs give."""
    sources.fetch(("standard",))
    r = CliRunner().invoke(app, ["build", "--check"])
    assert r.exit_code == 0, r.output
    assert "same as the shipped element list" in r.output


def test_build_needs_an_action():
    r = CliRunner().invoke(app, ["build"])
    assert r.exit_code == 2
