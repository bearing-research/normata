"""The element list of T/CICPA 0101–0114: each data element's identifier, names, type, representation and constraint,
and each table's columns in order with their keys.

Only these facts are shipped, not the standards' prose, in the Data Package src/normata/data/datapackage.json
(normata.package describes it). They are read from the published PDFs by `normata build` (normata.build) and are the
text's side of every comparison with the XSDs. A column's foreign key names the entity and element it refers to where
the text's wording could be resolved; ref_text keeps the text's own wording either way.
"""

from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class Representation:
    """A representation as the standards write it (C..25, C1, N..22,4, YYYY-MM-DD, …), parsed."""

    kind: str  # string, decimal, integer, date, time, datetime, compact_datetime, boolean
    length: int | None = None  # exact length (C1)
    max_length: int | None = None  # C..25; None for C..ul
    total_digits: int | None = None
    fraction_digits: int | None = None

    @classmethod
    def parse(cls, type_: str, text: str) -> Representation:
        t = text.strip()
        boolean = type_.startswith("布尔")
        if m := re.fullmatch(r"C(\d+)", t):
            return cls("boolean" if boolean else "string", length=int(m[1]))
        if m := re.fullmatch(r"C\.\.(\d+)", t):
            return cls("boolean" if boolean else "string", max_length=int(m[1]))
        if t == "C..ul":
            return cls("string")
        if m := re.fullmatch(r"N(?:\.\.)?(\d+),(\d+)", t):
            return cls("decimal", total_digits=int(m[1]), fraction_digits=int(m[2]))
        if m := re.fullmatch(r"N(?:\.\.)?(\d+)", t):
            return cls("integer", total_digits=int(m[1]), fraction_digits=0)
        kinds = {
            "YYYY-MM-DD": "date",
            "hh:mm:ss": "time",
            "YYYY-MM-DDThh:mm:ss": "datetime",
            "YYYYMMDDThhmmss": "compact_datetime",
        }
        if t in kinds:
            return cls(kinds[t])
        raise ValueError(f"unknown representation {text!r}")


@dataclass(frozen=True)
class Element:
    id: str  # nine digits: standard (4), group (2), number (3)
    zh: str
    en: str
    type: str  # 字符型, 数值型, 日期时间型, 布尔型
    repr: str
    required: bool  # 约束条件: 必选 (True) or 可选 (False)
    source: str
    standard: str  # T/CICPA 0101

    @property
    def constraint_text(self) -> str:
        return "必选" if self.required else "可选"

    @functools.cached_property
    def representation(self) -> Representation:
        return Representation.parse(self.type, self.repr)


@dataclass(frozen=True)
class Column:
    position: int
    element_id: str
    primary_key: bool
    foreign_key: bool
    ref_xsd: str | None
    ref_entity: str | None
    ref_element_id: str | None
    ref_text: str


@dataclass(frozen=True)
class Table:
    standard: str
    xsd: str  # the XSD (file format) the table belongs to: BAS, GL, SALE, …
    entity: str  # the XML element name of a row
    caption: str  # 业务部门表
    columns: tuple[Column, ...]

    @property
    def primary_key(self) -> tuple[Column, ...]:
        return tuple(c for c in self.columns if c.primary_key)


@dataclass(frozen=True)
class Registry:
    elements: dict[str, Element]
    tables: dict[tuple[str, str], Table]  # (xsd, entity)

    def table(self, xsd: str, entity: str) -> Table | None:
        return self.tables.get((xsd, entity))

    def xsds(self) -> list[str]:
        return sorted({x for x, _ in self.tables})

    def standards_of(self, xsd: str) -> list[str]:
        return sorted({t.standard for (x, _), t in self.tables.items() if x == xsd})


PACKAGE = "datapackage.json"


def package_text() -> str:
    """The shipped Data Package descriptor, as text."""
    return resources.files("normata.data").joinpath(PACKAGE).read_text(encoding="utf-8")


@functools.cache
def descriptor() -> dict:
    """The shipped Data Package descriptor (normata.package describes it)."""
    return json.loads(package_text())


def element_from(r: dict) -> Element:
    return Element(
        id=r["id"],
        zh=re.sub(r"\s+", "", r["zh"]),
        en=r["en"],
        type=r["type"],
        repr=r["repr"],
        required=r["constraint"] == "必选",
        source=r["source"],
        standard=r["standard"],
    )


def from_rows(elements: list[dict], columns: list[dict]) -> Registry:
    """A registry from flat rows: elements (id, zh, en, type, repr, constraint, source, standard) and table columns
    (standard, xsd, entity, caption, position, element_id, primary_key, foreign_key, ref_xsd, ref_entity,
    ref_element_id, ref_text; flags as "1" or "")."""
    grouped: dict[tuple[str, str], list[dict]] = {}
    for r in columns:
        grouped.setdefault((r["xsd"], r["entity"]), []).append(r)
    tables = {}
    for key, rows in grouped.items():
        cols = tuple(
            Column(
                position=int(r["position"]),
                element_id=r["element_id"],
                primary_key=r["primary_key"] == "1",
                foreign_key=r["foreign_key"] == "1",
                ref_xsd=r["ref_xsd"] or None,
                ref_entity=r["ref_entity"] or None,
                ref_element_id=r["ref_element_id"] or None,
                ref_text=r["ref_text"],
            )
            for r in rows
        )
        tables[key] = Table(rows[0]["standard"], key[0], key[1], rows[0]["caption"], cols)
    return Registry({e["id"]: element_from(e) for e in elements}, tables)


@functools.cache
def load() -> Registry:
    """The element list, from the shipped Data Package: its element definitions and each resource's text table."""
    d = descriptor()
    columns = []
    for res in d["resources"]:
        for c in res.get("cicpa:columns", ()):
            ref = c.get("ref", {})
            columns.append(
                {
                    "standard": res["cicpa:standard"],
                    "xsd": res["cicpa:format"],
                    "entity": res["cicpa:entity"],
                    "caption": res["cicpa:caption"],
                    "position": c["position"],
                    "element_id": c["id"],
                    "primary_key": "1" if c.get("primaryKey") else "",
                    "foreign_key": "1" if c.get("foreignKey") else "",
                    "ref_xsd": ref.get("format", ""),
                    "ref_entity": ref.get("entity", ""),
                    "ref_element_id": ref.get("id", ""),
                    "ref_text": c.get("refText", ""),
                }
            )
    return from_rows(d["cicpa:elements"], columns)
