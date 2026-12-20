"""Proposed corrections to the standards and their XSDs, applied only when asked (`--errata`).

data/errata.json lists 246 places where the standards' text and the official XSDs disagree, each with a proposed fix,
the side it changes (text, XSD or both), whether it is an obvious correction (勘误) or a judgement for the drafting
group (建议), the rule behind it and the reason. They are normata's proposals, not CICPA's: CICPA has not reviewed
them, and without `--errata` normata checks against the standards and XSDs as published.

What can be applied mechanically is in two lists per entry:

- `xsd_ops` (133): `nillable` (an element's nillable), `type` (its base type and facets), `rename` (its name). They
  are applied to the official XSDs as downloaded, both to the facts normata reads from them (`schema`) and to the XSD
  lxml validates with (`validator`).
- `text_ops` (196 of the 213 text fixes): `table_constraint` (必选/可选 for an element in one table, the per-table
  constraint column the errata propose for chapter 7), `repr`, `type`, `en` (an element's representation, data type,
  English name), `column_id` (a table column's element), `define` (a missing definition). Fixes to wording, to
  table names and to the 0108 restatements change nothing normata checks, nor does E231 (a spelling that differs only
  in case, which normata ignores when it matches names); adding a missing column to a table (E226) is not applied.

Each entry also lists, under `ads`, the fields of the AICPA Audit Data Standards that normata's crosswalks map to the
same element in the same table (`normata.crosswalk.counterparts`). ADS marks a field level 1 (required where the
system has it) or level 2 (recommended). Where a table's 必选/可选 differs between text and XSD and ADS has a field
with the same meaning there (relation `same` or `renamed`), rule R7 takes its level: level 1 is 必选, level 2 可选.
That settles 15 entries: it agrees with the XSD in 7, and in 8 it chose the text instead (the functional-currency
amount in six receivable and payable tables, the entry date and time of fixed-asset depreciation), so the XSD
changes. `partial` matches are listed and settle nothing; ADS's lengths are suggestions and do not override R3.

normata.spec.ERRATA bundles the corrected element list and XSDs; normata.spec.OFFICIAL is the published ones.
"""

from __future__ import annotations

import dataclasses
import functools
import json
from dataclasses import dataclass
from importlib import resources

from lxml import etree

from normata import registry, sources, xsd
from normata.registry import Registry

XS = "http://www.w3.org/2001/XMLSchema"
NS = {"xs": XS}


class ErrataError(ValueError):
    """An erratum's operation does not fit the file or element list it is applied to."""


@dataclass(frozen=True)
class Erratum:
    n: str  # E001
    problem: str  # the discrepancy report's section: 1a, 1b, 2a, …
    cls: str  # 勘误 (an obvious correction) or 建议 (a judgement)
    rule: str
    standard: str
    xsd: str
    table: str
    id: str
    zh: str
    en: str
    text_now: str
    xsd_now: str
    fix: str
    fix_text: bool
    fix_xsd: bool
    reason: str
    xsd_ops: tuple[dict, ...]
    text_ops: tuple[dict, ...]
    ads: tuple[dict, ...]  # the AICPA ADS fields mapped to this element in this table (crosswalk.counterparts)


@functools.cache
def load() -> tuple[Erratum, ...]:
    with resources.files("normata.data").joinpath("errata.json").open(encoding="utf-8") as f:
        rows = json.load(f)
    return tuple(_erratum(r) for r in rows)


def _erratum(r: dict) -> Erratum:
    return Erratum(
        n=r["n"],
        problem=r["problem"],
        cls=r["cls"],
        rule=r["rule"],
        standard=r["standard"],
        xsd=r["xsd"],
        table=r["table"],
        id=r["id"],
        zh=r["zh"],
        en=r["en"],
        text_now=r["text_now"],
        xsd_now=r["xsd_now"],
        fix=r["fix"],
        fix_text=bool(r["fix_text"]),
        fix_xsd=bool(r["fix_xsd"]),
        reason=r["reason"],
        xsd_ops=tuple(r["xsd_ops"]),
        text_ops=tuple(r["text_ops"]),
        ads=tuple(r["ads"]),
    )


def _xsd_ops(name: str) -> list[dict]:
    return [op for e in load() for op in e.xsd_ops if op["xsd"] == name]


# -- the XSDs ------------------------------------------------------------------------------------------------------


def apply_to_schema(schema: xsd.Schema, ops: list[dict]) -> xsd.Schema:
    """The facts of an XSD after the operations."""
    ents = {k: list(v) for k, v in schema.entities.items()}
    for op in ops:
        fields = ents.get(op["entity"])
        hits = [i for i, f in enumerate(fields or ()) if f.name == op["element"]]
        if fields is None or len(hits) != 1:
            raise ErrataError(f"{schema.name} {op['entity']} {op['element']}: not found once")
        i = hits[0]
        f = fields[i]
        if op["op"] == "nillable":
            fields[i] = dataclasses.replace(f, nillable=op["value"] == "true")
        elif op["op"] == "rename":
            fields[i] = dataclasses.replace(f, name=op["to"])
        elif op["op"] == "type":
            fac = {k: int(v) for k, v in op["facets"].items()}
            keep_min = f.min_length if op["base"] == "xs:string" else None
            fields[i] = xsd.Field(
                f.name,
                op["base"],
                f.nillable,
                length=fac.get("length"),
                min_length=fac.get("minLength", keep_min),
                max_length=fac.get("maxLength"),
                total_digits=fac.get("totalDigits"),
                fraction_digits=fac.get("fractionDigits"),
            )
        else:
            raise ErrataError(f"unknown XSD operation {op['op']!r}")
    return xsd.Schema(schema.name, schema.namespace, {k: tuple(v) for k, v in ents.items()})


def apply_to_tree(root: etree._Element, ops: list[dict]) -> None:
    """The same operations on the XSD document itself (for lxml)."""
    for op in ops:
        hits = root.xpath(
            "//xs:element[@name=$e]//xs:element[@name=$f]", namespaces=NS, e=op["entity"], f=op["element"]
        )
        if not isinstance(hits, list) or len(hits) != 1:
            raise ErrataError(f"{op['xsd']} {op['entity']} {op['element']}: not found once")
        el = hits[0]
        assert isinstance(el, etree._Element)
        if op["op"] == "nillable":
            el.set("nillable", op["value"])
        elif op["op"] == "rename":
            el.set("name", op["to"])
        elif op["op"] == "type":
            st = el.find("xs:simpleType", NS)
            if st is None:
                if el.get("type") is None or op["facets"]:
                    raise ErrataError(f"{op['xsd']} {op['element']}: no simple type to change")
                el.set("type", op["base"])
                continue
            r = st.find("xs:restriction", NS)
            if r is None:
                raise ErrataError(f"{op['xsd']} {op['element']}: no restriction")
            keep_min = r.find("xs:minLength", NS) if op["base"] == "xs:string" else None
            for c in list(r):
                r.remove(c)
            r.set("base", op["base"])
            if keep_min is not None:
                r.append(keep_min)
            for k, v in op["facets"].items():
                etree.SubElement(r, f"{{{XS}}}{k}", value=str(v))
        else:
            raise ErrataError(f"unknown XSD operation {op['op']!r}")


@functools.cache
def schema(name: str) -> xsd.Schema:
    """An official XSD's facts with the errata applied."""
    return apply_to_schema(xsd.official(name), _xsd_ops(name))


@functools.cache
def validator(name: str) -> etree.XMLSchema:
    """The official XSD with the errata applied, for lxml (kept in memory, never written out)."""
    root = etree.fromstring(sources.read("xsd", name), xsd.PARSER)
    apply_to_tree(root, _xsd_ops(name))
    return etree.XMLSchema(root)


# -- the element list -----------------------------------------------------------------------------------------------


@functools.cache
def element_list() -> Registry:
    """The element list with the text operations applied."""
    reg = registry.load()
    els = dict(reg.elements)
    tables = dict(reg.tables)
    for op in (op for e in load() for op in e.text_ops):
        kind = op["op"]
        if kind in ("repr", "type", "en"):
            if op["id"] not in els:
                raise ErrataError(f"{op['id']}: no such element")
            field = {"repr": "repr", "type": "type", "en": "en"}[kind]
            els[op["id"]] = dataclasses.replace(els[op["id"]], **{field: op["value"]})
        elif kind == "define":
            els[op["id"]] = registry.element_from(op)
        elif kind == "column_id":
            t = tables.get((op["xsd"], op["entity"]))
            if t is None or not any(c.element_id == op["from"] for c in t.columns):
                raise ErrataError(f"{op['xsd']} {op['entity']}: no column {op['from']}")
            cols = tuple(
                dataclasses.replace(c, element_id=op["to"]) if c.element_id == op["from"] else c for c in t.columns
            )
            tables[(op["xsd"], op["entity"])] = dataclasses.replace(t, columns=cols)
        elif kind != "table_constraint":
            raise ErrataError(f"unknown text operation {kind!r}")
    return Registry(els, tables)


@functools.cache
def table_constraints() -> dict[tuple[str, str, str], bool]:
    """(xsd, entity, element id) -> 必选, where the errata give an element its own constraint in one table."""
    return {
        (op["xsd"], op["entity"], op["id"]): op["value"] == "必选"
        for e in load()
        for op in e.text_ops
        if op["op"] == "table_constraint"
    }
