"""Spreadsheets as clients send them: read every sheet of an .xlsx, .xlsm, .xls, .xlsb, .ods or .csv into a grid of values.

Read with python-calamine (xls, xlsx, xlsb and ods in one reader). A cell's value is text, a Decimal, a date or a
datetime, or None when empty: numbers never stay floats (money is Decimal); a float stored by Excel is read at
Excel's own precision, 15 significant digits, which drops binary artefacts (0.30000000000000004) without cutting the
decimals of rates and unit prices (N..30,10). A merged range keeps its value in its top-left cell only, as the file
does; `merged` lists the ranges, and `header_text` spreads a merged header over the columns it covers. CSV files are read as UTF-8 (with or
without a byte-order mark), else GB18030, the two encodings Chinese accounting software exports.

Cells are addressed as Excel does: rows from 1, columns by letter (A, B, …, AA); `ref` writes 'Sheet!B12'.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal

import python_calamine as pc

SPREADSHEET_EXT = (".xlsx", ".xlsm", ".xls", ".xlsb", ".ods", ".csv", ".txt")  # .txt: delimited text, as .csv
_LETTERS = re.compile(r"[A-Z]{1,3}")


class UnreadableWorkbook(ValueError):
    """The file is not a spreadsheet this module can read."""


def col_letter(i: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def col_index(letters: str) -> int:
    """A → 0, AA → 26; ValueError if not column letters."""
    if not _LETTERS.fullmatch(letters):
        raise ValueError(letters)
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def is_letters(s: str) -> bool:
    return bool(_LETTERS.fullmatch(s))


def ref(sheet: str, row: int, col: int) -> str:
    """'Sheet!B12' for row 12 (from 1) and column index 1 (from 0)."""
    return f"{sheet}!{col_letter(col)}{row}"


def _value(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return repr(v)  # inf or nan: kept as text, so reading it as a number fails with the cell named
        return Decimal(format(v, ".15g"))  # Excel's precision; may carry an exponent (1E+16): write with format "f"
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, (dt.date, dt.datetime, dt.time, dt.timedelta)):
        return v
    s = str(v).replace("\r\n", "\n")
    return s if s.strip() else None


@dataclass
class Sheet:
    name: str
    rows: list[list]  # rows[r][c] for row r+1 and column c; ragged rows are padded to `width`
    merged: list[tuple[int, int, int, int]] = field(
        default_factory=list
    )  # (first row, first col, last row, last col), rows from 1, cols from 0

    @property
    def height(self) -> int:
        return len(self.rows)

    @property
    def width(self) -> int:
        return max((len(r) for r in self.rows), default=0)

    def cell(self, row: int, col: int):
        """The value at row (from 1) and column index (from 0), None outside the sheet."""
        if 1 <= row <= len(self.rows) and 0 <= col < len(self.rows[row - 1]):
            return self.rows[row - 1][col]
        return None

    def header_text(self, rows: list[int]) -> list[str]:
        """Each column's header over the given rows (from 1), parts joined with '/': a merged cell counts for every
        column it covers, a part repeated in the row below is written once. ['科目编码', '期初余额/借方', …]."""
        spread: dict[tuple[int, int], object] = {}
        for r1, c1, r2, c2 in self.merged:
            v = self.cell(r1, c1)
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    spread[(r, c)] = v
        out = []
        for c in range(self.width):
            parts: list[str] = []
            for r in rows:
                v = spread.get((r, c), self.cell(r, c))
                t = re.sub(r"\s+", "", str(v)) if v is not None else ""
                if t and (not parts or parts[-1] != t):
                    parts.append(t)
            out.append("/".join(parts))
        return out


@dataclass
class Workbook:
    file_name: str
    sheets: list[Sheet]

    def sheet(self, name: str) -> Sheet:
        for s in self.sheets:
            if s.name == name:
                return s
        raise KeyError(name)


def is_spreadsheet(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in SPREADSHEET_EXT


def read(path: str, file_name: str | None = None) -> Workbook:
    """Every visible and hidden worksheet of the file at path. file_name, if given, is the name that says what kind of
    file it is (for a copy stored under another name). Raises UnreadableWorkbook."""
    name = file_name or os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    if ext not in SPREADSHEET_EXT:
        raise UnreadableWorkbook(f"not a spreadsheet: {name} (readable: {', '.join(SPREADSHEET_EXT)})")
    if ext in (".csv", ".txt"):
        with open(path, "rb") as f:
            return Workbook(name, [_csv(f.read(), os.path.splitext(name)[0])])
    try:
        with open(path, "rb") as f:
            wb = pc.CalamineWorkbook.from_filelike(io.BytesIO(f.read()))
        sheets = []
        for meta in wb.sheets_metadata:
            if meta.typ != pc.SheetTypeEnum.WorkSheet:
                continue  # chart sheets and macro sheets hold no cells
            s = wb.get_sheet_by_name(meta.name)
            rows = [[_value(v) for v in r] for r in s.to_python(skip_empty_area=False)]
            merged = [(a[0] + 1, a[1], b[0] + 1, b[1]) for a, b in (s.merged_cell_ranges or [])]
            sheets.append(Sheet(meta.name, rows, merged))
    except (pc.CalamineError, pc.PasswordError, pc.XmlError, pc.ZipError, OSError, ValueError) as e:
        raise UnreadableWorkbook(
            f"cannot read {name}: {str(e).splitlines()[0][:120] if str(e) else type(e).__name__}"
        ) from e
    return Workbook(name, sheets)


def _csv(data: bytes, name: str) -> Sheet:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise UnreadableWorkbook("CSV file is neither UTF-8 nor GB18030")
    try:
        dialect = csv.Sniffer().sniff(
            text[:4096], delimiters=",\t;|"
        )  # | for the AICPA Audit Data Standards' flat files
    except csv.Error:
        dialect = csv.excel
    rows = [[_value(v) for v in r] for r in csv.reader(io.StringIO(text), dialect)]
    width = max((len(r) for r in rows), default=0)
    return Sheet(name, [r + [None] * (width - len(r)) for r in rows])
