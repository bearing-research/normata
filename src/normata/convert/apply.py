"""Apply a mapping to the spreadsheets a client sent, by rule, and write the CICPA XML.

Every value is read from the cell the mapping names and converted to its element's XSD type; nothing is guessed. A
cell that cannot be read (a date that is not a date, text in an amount) is an Issue naming the cell
('余额表.xlsx/Sheet1!D12'), and its element is left empty, so the file written shows the gap when it is validated.
Rows the mapping skips are listed with the reason, so nothing is dropped unseen, and each row written keeps the cell
range it came from (lineage).
"""

from __future__ import annotations

import datetime as dt
import fnmatch
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from normata import xmlfile, xsd
from normata.convert import workbook
from normata.convert.mapping import Mapping, Source, Table
from normata.convert.workbook import Sheet, Workbook, col_index, col_letter, is_letters

DATE_FORMATS = ["%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%Y年%m月%d日"]
# %H%M before %H%M%S: ADS writes HHMM, which %H%M%S reads wrongly (1012 as 10:01:02)
TIME_FORMATS = ["%H:%M:%S", "%H:%M", "%H%M", "%H%M%S"]
TRUE = {"true", "1", "是", "y", "yes", "√", "t"}
FALSE = {"false", "0", "否", "n", "no", "×", "f"}
_TIME_PART = re.compile(r"[ T]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?$")


class MappingError(ValueError):
    """The mapping cannot be applied at all: no file or sheet matches, a column is not in the header, an element
    is not in the entity."""


@dataclass
class Issue:
    ref: str  # file/sheet!B12
    entity: str
    element: str
    message: str


@dataclass
class Skipped:
    ref: str
    reason: str


@dataclass
class Result:
    format: str
    rows: list[tuple[str, dict[str, str | None]]] = field(default_factory=list)
    lineage: list[tuple[str, int, str]] = field(default_factory=list)  # entity, row number, source rows
    issues: list[Issue] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # optional tables with no file, columns left out


# -- values -------------------------------------------------------------------------------------------------------------


def _text(v: object) -> str | None:
    if v is None:
        return None
    if isinstance(v, Decimal):
        return format(v.to_integral_value(), "f") if v == v.to_integral_value() else format(v.normalize(), "f")
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, dt.datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    s = str(v).strip()
    return s or None


def number(v: object) -> Decimal:
    """A Decimal from a cell: thousands separators, currency signs, full-width characters and (parentheses) for a
    negative amount are understood. ValueError if it is not a number."""
    if isinstance(v, Decimal):
        return v
    if isinstance(v, bool) or v is None:
        raise ValueError(f"{v!r} is not a number")
    s = unicodedata.normalize("NFKC", str(v)).strip().replace(",", "").replace("¥", "").replace(" ", "")
    s = s.replace("−", "-")
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    try:
        d = Decimal(s)
    except InvalidOperation as e:
        raise ValueError(f"{v!r} is not a number") from e
    if not d.is_finite():
        raise ValueError(f"{v!r} is not a number")
    return -d if neg else d


def _parse(s: str, formats: list[str], kind: str):
    for f in formats:
        try:
            p = dt.datetime.strptime(s, f)
        except ValueError:
            continue
        return p.time() if kind == "time" else p.date() if kind == "date" else p
    raise ValueError(f"{s!r} is not a {kind} in a known format (give date_formats)")


def typed(f: xsd.Field, v: object, date_formats: list[str]) -> str | None:
    """The cell's value as the element's XSD type writes it; None when empty. ValueError if it cannot be."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if f.base == "xs:string":
        return _text(v)
    if f.base == "xs:decimal":
        d = number(v)
        return xmlfile.lexical(d.normalize() if d == d.to_integral_value() else d)
    if f.base == "xs:boolean":
        if isinstance(v, bool):
            return "true" if v else "false"
        s = (_text(v) or "").lower()
        if s in TRUE:
            return "true"
        if s in FALSE:
            return "false"
        raise ValueError(f"{v!r} is not a yes/no value")
    s = unicodedata.normalize("NFKC", str(v)).strip() if isinstance(v, str) else None
    if f.base == "xs:date":
        if isinstance(v, dt.datetime):
            return v.date().isoformat()
        if isinstance(v, dt.date):
            return v.isoformat()
        if s is not None:
            fmts = date_formats + DATE_FORMATS
            try:
                return _parse(s, fmts, "date").isoformat()
            except ValueError:
                bare = _TIME_PART.sub("", s)  # '2025-01-03 00:00:00' or '2025-01-03T08:30': the date alone
                if bare == s:
                    raise
                return _parse(bare, fmts, "date").isoformat()
    if f.base == "xs:time":
        if isinstance(v, dt.datetime):
            return v.time().isoformat()
        if isinstance(v, dt.time):
            return v.isoformat()
        if s is not None:
            if s.isdigit() and len(s) in (3, 5):  # a leading zero lost (930, 91205): HMM or HMMSS, not HHM or HHMMS
                s = "0" + s
            return _parse(s, TIME_FORMATS, "time").isoformat()
    if f.base == "xs:dateTime":
        if isinstance(v, dt.datetime):
            return v.isoformat()
        if isinstance(v, dt.date):
            return dt.datetime.combine(v, dt.time()).isoformat()
        if s is not None:
            fmts = [f"{d} {t}" for d in date_formats + DATE_FORMATS for t in TIME_FORMATS]
            fmts += [f"{d}T{t}" for d in DATE_FORMATS for t in TIME_FORMATS]
            return _parse(s, fmts + date_formats + DATE_FORMATS, "datetime").isoformat()
    raise ValueError(f"{v!r} is not a valid {f.base}")


# -- tables -------------------------------------------------------------------------------------------------------------


def _merged_over(sheet: Sheet, header_rows: list[int], cols: list[int]) -> bool:
    """Whether one merged header cell covers exactly these columns (项目 over C:D)."""
    first, last = min(cols), max(cols)
    if cols != list(range(first, last + 1)):
        return False
    return any(
        c1 == first and c2 == last and any(r1 <= r <= r2 for r in header_rows) for r1, c1, r2, c2 in sheet.merged
    )


def _columns(sheet: Sheet, header: list[str], header_rows: list[int], names: set[str], where: str) -> dict[str, int]:
    """Each column the table names, to its index: by header text, else by letter. A header that covers several
    columns (one merged cell, or equal text) is refused: which column holds the values is the mapping's to say."""
    out = {}
    for n in names:
        key = re.sub(r"\s+", "", n)
        hits = [i for i, h in enumerate(header) if h == key]
        if len(hits) > 1:
            letters = ", ".join(col_letter(i) for i in hits)
            if _merged_over(sheet, header_rows, hits):
                raise MappingError(
                    f"{where}: header {n!r} is one cell merged over columns {letters}; name the column that holds the "
                    f"values by its letter"
                )
            raise MappingError(f"{where}: header {n!r} is in columns {', '.join(col_letter(i) for i in hits)}")
        if hits:
            out[n] = hits[0]
        elif is_letters(n):
            if col_index(n) >= sheet.width:
                raise MappingError(
                    f"{where}: no column {n!r}: not in the header, and the sheet ends at column "
                    f"{col_letter(sheet.width - 1) if sheet.width else '(none)'}"
                )
            out[n] = col_index(n)
        else:
            found = ", ".join(h for h in header if h) or "(none)"
            raise MappingError(f"{where}: no column {n!r}; the header has: {found}")
    return out


def _needed(t: Table) -> set[str]:
    names = {f.column for f in t.skip} | set(t.fill_down)
    for s in t.sources().values():
        if s.column:
            names.add(s.column)
        if s.template:
            names |= set(re.findall(r"\{([^{}]+)\}", s.template))
        if s.debit_credit:
            names |= {s.debit_credit.debit, s.debit_credit.credit}
        if s.line_number:
            names |= set(s.line_number.group)
    return names


def _present(header: list[str], t: Table) -> set[str]:
    """The columns of the table's elements that the header has, by text or letter."""
    have = set(header)
    return {
        s.column
        for s in t.sources().values()
        if s.column is not None and (re.sub(r"\s+", "", s.column) in have or is_letters(s.column))
    }


def _sheets(books: list[Workbook], t: Table) -> list[tuple[Workbook, Sheet]]:
    if t.file is None:
        if len(books) != 1:
            raise MappingError(f"{t.entity}: more than one file given, so the table must name its file")
        chosen = books
    else:
        chosen = [b for b in books if fnmatch.fnmatch(b.file_name, t.file)]
        if not chosen and t.optional:
            return []
        if not chosen:
            raise MappingError(f"{t.entity}: no file matches {t.file!r}")
    out = [(b, s) for b in chosen for s in b.sheets if any(fnmatch.fnmatch(s.name, p) for p in t.sheets)]
    if not out:
        raise MappingError(f"{t.entity}: no sheet matches {t.sheets}")
    return out


def _value(src: Source, get: Callable[[str], object], counters: dict) -> object:
    if src.column is not None:
        v = get(src.column)
    elif src.template is not None:
        v = re.sub(r"\{([^{}]+)\}", lambda m: _text(get(m[1])) or "", src.template)
    elif src.value is not None:
        v = src.value
    elif src.debit_credit is not None:
        dc = src.debit_credit
        d, c = get(dc.debit), get(dc.credit)
        dv = number(d) if _text(d) else Decimal(0)
        cv = number(c) if _text(c) else Decimal(0)
        if dc.give == "signed":
            v = dv - cv
        elif dv and cv:
            raise ValueError(f"both debit ({dv}) and credit ({cv}) are filled")
        elif dc.give == "amount":
            v = dv or cv
        else:
            v = dc.debit_word if dv else dc.credit_word if cv else None
    else:
        assert src.line_number is not None
        key = tuple(_text(get(c)) for c in src.line_number.group)
        counters[key] = counters.get(key, 0) + 1
        v = counters[key]
    if src.pattern is not None and v is not None:
        t = _text(v)
        m = re.search(src.pattern, t or "")
        if m is None and t is not None:
            raise ValueError(f"{t!r} does not match the pattern {src.pattern!r}")
        v = (m.group(1) if m.groups() else m.group(0)) if m else None
        if m is not None and v is None:
            raise ValueError(f"{t!r} matches the pattern {src.pattern!r}, but its first group is empty")
    if src.map and _text(v) in src.map:
        v = src.map[_text(v) or ""]
    if src.negate and v is not None:
        v = -number(v)
    return v


def _table(t: Table, books: list[Workbook], schema: xsd.Schema, res: Result) -> None:
    if t.entity not in schema.entities:
        raise MappingError(f"{t.entity} is not an entity of {schema.name}")
    fields = {f.name: f for f in schema.entities[t.entity]}
    sources = t.sources()
    unknown = [e for e in sources if e not in fields]
    if unknown:
        raise MappingError(f"{t.entity} has no element {', '.join(unknown)}")
    sheets = _sheets(books, t)
    if not sheets:
        res.notes.append(f"{t.entity}: no file matches {t.file!r}; left out")
        return
    skips = [(r.column, re.compile(r.pattern)) for r in t.skip]
    counters: dict[str, dict] = {e: {} for e in sources}
    per_sheet = [e for e, s in sources.items() if s.line_number and s.line_number.per_sheet]
    number_in_entity = sum(1 for e, _ in res.rows if e == t.entity)
    if t.drop_missing:
        book, sheet = sheets[0]
        present = _present(sheet.header_text(t.header_rows), t)
        for e, src in list(sources.items()):
            if src.column is not None and src.column not in present:
                res.notes.append(f"{t.entity}.{e}: no column {src.column!r} in {book.file_name}; left out")
                del sources[e]
        t = t.model_copy(update={"elements": dict(sources)})
    for book, sheet in sheets:
        where = f"{book.file_name}/{sheet.name}"
        header = sheet.header_text(t.header_rows)
        cols = _columns(sheet, header, t.header_rows, _needed(t), where)
        start = t.data_start or max(t.header_rows) + 1
        above: dict[str, object] = {}
        for e in per_sheet:
            counters[e] = {}
        for r in range(start, sheet.height + 1):
            cells = sheet.rows[r - 1]
            ref = f"{where}!{r}"
            if all(c is None for c in cells):
                continue
            row = {n: sheet.cell(r, i) for n, i in cols.items()}
            given = {}
            for n in t.fill_down:
                if row[n] is None or (isinstance(row[n], str) and not str(row[n]).strip()):
                    row[n] = above.get(n)
                else:
                    given[n] = row[n]
            hit = next((c for c, p in skips if p.search(_text(row[c]) or "")), None)
            if hit is not None:
                res.skipped.append(Skipped(ref, f"{hit}: {_text(row[hit])}"))
                continue  # a skipped row (a subtotal) gives nothing to the rows below
            above.update(given)
            values: dict[str, str | None] = {}
            for e, src in sources.items():
                try:
                    raw = _value(src, row.__getitem__, counters[e])
                    values[e] = typed(fields[e], raw, src.date_formats)
                except ValueError as ex:
                    cell = f"{where}!{col_letter(cols[src.column])}{r}" if src.column else ref
                    res.issues.append(Issue(cell, t.entity, e, str(ex)))
                    values[e] = None
            res.rows.append((t.entity, values))
            number_in_entity += 1
            res.lineage.append((t.entity, number_in_entity, ref))


def convert(mapping: Mapping, files: Sequence[str | Path]) -> Result:
    """Rows for the mapping's format from the files, with issues, skipped rows and lineage. Raises MappingError
    or workbook.UnreadableWorkbook."""
    schema = xsd.official(mapping.format.upper())
    books = [workbook.read(str(p)) for p in files]
    res = Result(schema.name)
    order = {e: i for i, e in enumerate(schema.order)}
    tables = sorted(mapping.tables, key=lambda t: order.get(t.entity, -1))
    for t in tables:
        _table(t, books, schema, res)
    if sum(": no file matches " in n for n in res.notes) == len(tables):
        raise MappingError("no table of the mapping matches any of the files given")
    return res


def write(res: Result, path: str | Path) -> int:
    return xmlfile.write(path, res.format, res.rows, grouped=True)
