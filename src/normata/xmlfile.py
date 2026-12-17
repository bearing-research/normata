"""Read and write files in a CICPA XML format, row by row.

A row is a dict from element name (as the XSD spells it) to its value as text, or None for xsi:nil. Reading streams
the file, so a file of any size can be read; it does not check the file (that is `normata.validate`). Writing takes
rows in any order and any Python values (str, int, Decimal, bool, date, time, datetime, or None), writes every
entity's rows together in the XSD's order and each row's elements in the XSD's order, and writes a missing or None
value as xsi:nil where the element is nillable and as an empty element where it is not, so that a missing value
shows up when the file is validated rather than being made up.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from lxml import etree

from normata import xsd

XSI = "http://www.w3.org/2001/XMLSchema-instance"
XSI_NIL = f"{{{XSI}}}nil"


class ReadError(ValueError):
    """The file is not well-formed XML, or is empty."""


class WriteError(ValueError):
    """A row cannot be written: an unknown entity or element, or a value of a type with no XML form."""


@dataclass
class Row:
    entity: str
    values: dict[str, str | None]


def read(path: str | Path) -> tuple[str, Iterator[Row]]:
    """The file's format (its root element: GL) and an iterator over its rows."""
    with open(path, "rb") as fh:
        try:
            for _, el in etree.iterparse(
                fh, events=("start",), resolve_entities=False, no_network=True, load_dtd=False
            ):
                root = etree.QName(el).localname
                break
            else:
                raise ReadError(f"{path}: empty file")
        except etree.XMLSyntaxError as e:
            raise ReadError(f"{path}: {e}") from e
    return root, _rows(path)


def _rows(path: str | Path) -> Iterator[Row]:
    try:
        yield from _parse(path)
    except etree.XMLSyntaxError as e:
        raise ReadError(f"{path}: {e}") from e


def _parse(path: str | Path) -> Iterator[Row]:
    with open(path, "rb") as fh:
        depth = 0
        row: Row | None = None
        for event, el in etree.iterparse(
            fh, events=("start", "end"), resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True
        ):
            if event == "start":
                depth += 1
                if depth == 2:
                    row = Row(etree.QName(el).localname, {})
                continue
            if depth == 3 and row is not None:
                nil = el.get(XSI_NIL, "").strip() in ("true", "1")
                row.values[etree.QName(el).localname] = None if nil else "".join(el.itertext())
            elif depth == 2 and row is not None:
                yield row
                row = None
                el.clear()
                parent = el.getparent()
                while parent is not None and el.getprevious() is not None:
                    del parent[0]
            depth -= 1


def lexical(value: object) -> str | None:
    """A Python value as XML Schema writes it; None stays None."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise WriteError(f"{value} has no XML form")
        return format(value, "f")
    if isinstance(value, dt.datetime):
        return value.isoformat(timespec="microseconds" if value.microsecond else "seconds")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dt.time):
        return value.isoformat(timespec="microseconds" if value.microsecond else "seconds")
    raise WriteError(f"a {type(value).__name__} has no XML form; give str, int, Decimal, bool, date, time or datetime")


def write(
    path: str | Path,
    format_name: str,
    rows: Iterable[tuple[str, Mapping[str, object]]],
    schema: xsd.Schema | None = None,
    grouped: bool = False,
) -> int:
    """Write (entity, values) rows as a file in the format named (GL). Returns the number of rows written.

    The XSD wants each entity's rows together and the entities in its order, so rows are held in memory and sorted,
    unless grouped=True says they already come so: then they are written as they come, and a row out of that order
    is refused."""
    schema = schema or xsd.official(format_name.upper())
    if not grouped:
        by_entity: dict[str, list[Mapping[str, object]]] = {e: [] for e in schema.order}
        for entity, values in rows:
            if entity not in by_entity:
                raise WriteError(f"{entity} is not an entity of {schema.name}")
            by_entity[entity].append(values)
        rows = ((e, v) for e, items in by_entity.items() for v in items)
    ns = schema.namespace
    order = {e: i for i, e in enumerate(schema.order)}
    names = {e: {f.name for f in fs} for e, fs in schema.entities.items()}
    path = Path(path)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        n = _write(tmp, schema, rows, ns, order, names)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return n


def _write(tmp: Path, schema: xsd.Schema, rows, ns: str, order: dict[str, int], names: dict[str, set[str]]) -> int:
    n, last = 0, -1
    with etree.xmlfile(str(tmp), encoding="UTF-8") as xf:
        xf.write_declaration()
        with xf.element(f"{{{ns}}}{schema.name}", nsmap={None: ns, "xsi": XSI}):
            for entity, values in rows:
                if entity not in order:
                    raise WriteError(f"{entity} is not an entity of {schema.name}")
                if order[entity] < last:
                    raise WriteError(f"{entity} after {schema.order[last]}: rows must come grouped in the XSD's order")
                last = order[entity]
                unknown = set(values) - names[entity]
                if unknown:
                    raise WriteError(f"{entity} has no element {', '.join(sorted(unknown))}")
                xf.write("\n  ")
                with xf.element(f"{{{ns}}}{entity}"):
                    for f in schema.entities[entity]:
                        v = lexical(values.get(f.name))
                        xf.write("\n    ")
                        if v is None and f.nillable:
                            with xf.element(f"{{{ns}}}{f.name}", {XSI_NIL: "true"}):
                                pass
                        else:
                            with xf.element(f"{{{ns}}}{f.name}"):
                                if v:
                                    try:
                                        xf.write(v)
                                    except ValueError as e:  # control characters, which XML 1.0 cannot hold
                                        raise WriteError(f"{entity} row {n + 1}, {f.name}: {e}") from e
                    xf.write("\n  ")
                n += 1
            xf.write("\n")
    return n
