"""Crosswalks from other audit data standards to the CICPA element list.

`data/crosswalk-ads-gl.json`, `-ads-o2c.json` and `-ads-p2p.json` map the AICPA Audit Data Standards' General
Ledger, Order to Cash and Procure to Pay standards (July 2015) to the CICPA element list (T/CICPA 0101, 0102, 0103,
0105, 0106, 0107); `-ads-inventory.json` and `-ads-fa.json` map its Inventory (March 2017) and Fixed Asset
(December 2017) subledger standards to T/CICPA 0109 and 0110. For each ADS field: its place, name, level, type and suggested length, and the CICPA fields it
corresponds to, with a relation (`same`, `renamed`, `partial`, `none`) and a short note written for normata. No text
of the ADS documents is kept. The files are the source and are edited by hand; the mapping was made by reading both
standards' element names and meanings. `-ads-base.json` maps the Base Standard (July 2015: users, business units,
segments, tax authorities) to T/CICPA 0101, read from XBRL Japan's translation, which prints the English field names,
since the AICPA no longer publishes the English edition. A field may list `values`, ADS's fixed codes and what CICPA
writes for them; the convert mappings translate those.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from importlib import resources

from normata import package

RELATIONS = ("same", "renamed", "partial", "none")
NAMES = ("ads-base", "ads-gl", "ads-o2c", "ads-p2p", "ads-inventory", "ads-fa")


class CrosswalkError(ValueError):
    """A crosswalk names a CICPA field the element list does not have, or is malformed."""


@dataclass(frozen=True)
class Row:
    table: str
    position: int
    name: str
    level: int
    type: str
    relation: str
    cicpa: tuple[tuple[str, str], ...]
    note: str


@functools.cache
def load(name: str) -> dict:
    if name not in NAMES:
        raise CrosswalkError(f"no crosswalk {name!r}; there is {', '.join(NAMES)}")
    text = resources.files("normata.data").joinpath(f"crosswalk-{name}.json").read_text(encoding="utf-8")
    return json.loads(text)


def rows(name: str) -> list[Row]:
    return [
        Row(
            t["name"],
            f["position"],
            f["name"],
            f["level"],
            f["type"],
            f["relation"],
            tuple((r, c) for r, c in f["cicpa"]),
            f.get("note", ""),
        )
        for t in load(name)["tables"]
        for f in t["fields"]
    ]


def check(name: str) -> list[str]:
    """What is wrong with a crosswalk: unknown relations, CICPA fields that do not exist, or targets that disagree
    with the relation. Empty when it is sound."""
    fields = {(r["name"], f["name"]) for r in package.descriptor()["resources"] for f in r["schema"]["fields"]}
    problems = []
    for row in rows(name):
        where = f"{row.table}.{row.name}"
        if row.relation not in RELATIONS:
            problems.append(f"{where}: unknown relation {row.relation!r}")
        if (row.relation == "none") != (not row.cicpa):
            problems.append(f"{where}: relation {row.relation} with {len(row.cicpa)} CICPA fields")
        problems += [f"{where}: no CICPA field {r}.{c}" for r, c in row.cicpa if (r, c) not in fields]
    return problems


def unmapped(name: str) -> list[tuple[str, str]]:
    """The CICPA fields of the resources a crosswalk reaches that no field of it maps to."""
    used = {t for row in rows(name) for t in row.cicpa}
    reached = sorted({r for r, _ in used})
    return [
        (r["name"], f["name"])
        for r in package.descriptor()["resources"]
        if r["name"] in reached
        for f in r["schema"]["fields"]
        if (r["name"], f["name"]) not in used
    ]


def counterparts(fmt: str, entity: str, element: str) -> list[dict]:
    """The ADS fields every crosswalk maps to one CICPA element in one table: crosswalk, ADS table and field, level
    (1: required where the system has it, 2: recommended) and relation. Used as evidence in normata's errata."""
    res = {(r["cicpa:format"], r["cicpa:entity"]): r["name"] for r in package.descriptor()["resources"]}
    target = (res.get((fmt, entity)), element)
    return [
        {"crosswalk": name, "table": row.table, "field": row.name, "level": row.level, "relation": row.relation}
        for name in NAMES
        for row in rows(name)
        if target in row.cicpa
    ]


def _file_pattern(table: dict) -> str:
    """The ADS file name for a table: its name, then its dates (Sales_Orders_20260101_20261231.txt), or a dot or
    underscore for a table without dates (Chart_Of_Accounts.txt), so that Sales_Orders does not also match
    Sales_Orders_Lines."""
    return f"{table['name']}_[0-9]*" if "YYYYMMDD" in table["file"] else f"{table['name']}[._]*"


def mappings(name: str) -> tuple[dict[str, dict], list[str]]:
    """Convert mappings (`normata.convert`) that read ADS flat files into CICPA's formats, one per format, from the
        crosswalk's `same` and `renamed` fields; and notes on what was left out. A table whose file is not given, and a
    field its file lacks, are left out when converting, and the conversion's notes say so. Each ADS field becomes the column of
        the CICPA element it corresponds to; partial matches are left to a person. Code values (debit and credit, for
        one) are copied as ADS writes them."""
    res = {r["name"]: r for r in package.descriptor()["resources"]}
    out: dict[str, dict] = {}
    notes: list[str] = []
    for t in load(name)["tables"]:
        by_resource: dict[str, dict[str, str | dict]] = {}
        for f in t["fields"]:
            if f["relation"] not in ("same", "renamed") or len(f["cicpa"]) != 1:
                continue
            (r, c) = f["cicpa"][0]
            elements = by_resource.setdefault(r, {})
            if c in elements:
                notes.append(f"{t['name']}.{f['name']}: {r}.{c} already comes from {elements[c]}; left out")
                continue
            # a field whose values ADS fixes and CICPA writes otherwise carries them: {"Active": "true", ...}
            elements[c] = {"column": f["name"], "map": f["values"]} if f.get("values") else f["name"]
        for r, elements in by_resource.items():
            fmt, entity = res[r]["cicpa:format"], res[r]["cicpa:entity"]
            m = out.setdefault(fmt, {"format": fmt, "name": f"{name} to {fmt}", "tables": []})
            m["tables"].append(
                {
                    "entity": entity,
                    "file": _file_pattern(t),
                    "optional": True,
                    "drop_missing": True,
                    "elements": elements,
                }
            )
    return out, notes
