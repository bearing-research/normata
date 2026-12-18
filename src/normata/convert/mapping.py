"""A mapping: where each element of a CICPA entity comes from in the spreadsheets a client sent.

A mapping names, for one format, one or more tables: which file and sheets hold an entity's rows, where the header
is, which rows to skip, and for each element of the entity its source. A source is one of:

- column: a column, by its header text ('凭证号', or '期初余额/借方' for a two-row header with a merged cell above)
  or by its letter ('C') where there is no header;
- template: text made from several columns, '{凭证字}-{凭证号}';
- value: the same text on every row ('CNY');
- debit_credit: a debit and a credit column, giving the amount, the signed amount (debit positive) or the side;
- line_number: the row's number within a group of rows sharing some columns (lines of one voucher).

and may be refined with pattern (a regular expression; its first group, or the whole match, is kept), map (exact
values replaced: {'借': 'D', '贷': 'C'}), negate, and date_formats (how a date written as text is read). Values are
read by rule, never guessed: a cell that cannot be read as its element's type is an issue naming the cell.

Mappings are JSON; `normata mapping-schema` prints the JSON Schema, for a person or an agent writing one.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _regex(p: str | None) -> str | None:
    if p is not None:
        try:
            re.compile(p)
        except re.error as e:
            raise ValueError(f"not a regular expression: {p!r} ({e})") from e
    return p


class RowFilter(Strict):
    column: str = Field(description="Column to look in (header text or letter)")
    pattern: str = Field(description="Regular expression searched for in the column's text, e.g. '合计|小计|承前页'")

    _pattern = field_validator("pattern")(_regex)


class DebitCredit(Strict):
    debit: str = Field(description="Debit column")
    credit: str = Field(description="Credit column")
    give: Literal["amount", "signed", "side"] = Field(
        description="amount: the non-zero side's amount; signed: debit minus credit; side: debit_word or credit_word"
    )
    debit_word: str = "D"
    credit_word: str = "C"


class LineNumber(Strict):
    group: list[str] = Field(description="Columns whose values together identify the group (e.g. the voucher number)")
    per_sheet: bool = Field(
        True, description="Count each sheet separately (voucher numbers that restart on a sheet per month)"
    )


class Source(Strict):
    column: str | None = None
    template: str | None = Field(None, description="'{header}' placeholders, e.g. '{凭证字}-{凭证号}'")
    value: str | None = Field(None, description="A constant")
    debit_credit: DebitCredit | None = None
    line_number: LineNumber | None = None
    pattern: str | None = Field(None, description="Regular expression; its first group (or the match) is kept")
    map: dict[str, str] = Field(default_factory=dict, description="Exact values replaced, after pattern")
    negate: bool = Field(False, description="Change the sign of a number")
    date_formats: list[str] = Field(
        default_factory=list, description="strptime formats for dates written as text; common ones are tried anyway"
    )

    @model_validator(mode="after")
    def _one(self):
        given = [
            n for n in ("column", "template", "value", "debit_credit", "line_number") if getattr(self, n) is not None
        ]
        if len(given) != 1:
            raise ValueError(f"give exactly one of column, template, value, debit_credit, line_number (got {given})")
        _regex(self.pattern)
        return self


class Table(Strict):
    entity: str = Field(description="The CICPA entity these rows become, e.g. GL_Details")
    file: str | None = Field(None, description="File name pattern ('*序时账*'); may be left out if only one file")
    optional: bool = Field(False, description="Leave the table out, rather than fail, when no file matches")
    drop_missing: bool = Field(
        False, description="Leave out elements whose column is not in the header, rather than fail (said in the notes)"
    )
    sheets: list[str] = Field(["*"], description="Sheet name patterns, in workbook order")
    header_rows: list[Annotated[int, Field(ge=1)]] = Field(
        [1], min_length=1, description="Header row numbers (from 1); [3, 4] for a two-row header"
    )
    data_start: int | None = Field(None, ge=1, description="First data row; default: after the last header row")
    skip: list[RowFilter] = Field(default_factory=list, description="Rows matching any filter are skipped")
    fill_down: list[str] = Field(default_factory=list, description="Columns whose empty cells take the value above")
    elements: dict[str, Source | str] = Field(
        description="Element name (as the XSD spells it) to its source; a plain string is a column"
    )

    def sources(self) -> dict[str, Source]:
        return {k: Source(column=v) if isinstance(v, str) else v for k, v in self.elements.items()}


class Mapping(Strict):
    format: str = Field(description="The CICPA format written: GL, BAS, SALE, …")
    name: str = ""
    tables: list[Table]


def load(path: str | Path) -> Mapping:
    return Mapping.model_validate_json(Path(path).read_text(encoding="utf-8"))


def json_schema() -> str:
    return json.dumps(Mapping.model_json_schema(), ensure_ascii=False, indent=2)
