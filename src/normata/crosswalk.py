"""Crosswalks from other audit data standards to the CICPA element list.

`data/crosswalk-ads-gl.json`, `-ads-o2c.json` and `-ads-p2p.json` map the AICPA Audit Data Standards' General
Ledger, Order to Cash and Procure to Pay standards (July 2015) to the CICPA element list (T/CICPA 0101, 0102, 0103,
0105, 0106, 0107): for each ADS field, its place, name, level, type and suggested length, and the CICPA fields it
corresponds to, with a relation (`same`, `renamed`, `partial`, `none`) and a short note written for normata. No text
of the ADS documents is kept. The files are the source and are edited by hand; the mapping was made by reading both
standards' element names and meanings and has not been tried on a real ADS extract.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from importlib import resources

from normata import package

RELATIONS = ("same", "renamed", "partial", "none")
NAMES = ("ads-gl", "ads-o2c", "ads-p2p")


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
