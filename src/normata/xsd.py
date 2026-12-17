"""Read an official XSD into the facts the validator and writer need.

CICPA's XSDs share one shape: a root element (named as the file: GL) whose sequence refers to each entity, zero or
more times, in a fixed order; each entity a sequence of simple elements, each exactly once (minOccurs and maxOccurs
1), optional ones marked nillable="true"; types are xs:string (length, minLength, maxLength), xs:decimal
(totalDigits, fractionDigits), xs:boolean, xs:date, xs:time and xs:dateTime. `parse` refuses a schema outside that
shape, so a reissued XSD that uses more of XML Schema is noticed rather than half-checked.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from normata import sources

XS = "{http://www.w3.org/2001/XMLSchema}"
BASES = {"xs:string", "xs:decimal", "xs:boolean", "xs:date", "xs:time", "xs:dateTime"}
FACETS = {"length", "minLength", "maxLength", "totalDigits", "fractionDigits"}
PARSER = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)


class UnsupportedSchema(Exception):
    """The XSD uses a construct outside the shape normata handles."""


@dataclass(frozen=True)
class Field:
    name: str
    base: str  # xs:string, xs:decimal, …
    nillable: bool
    length: int | None = None
    min_length: int | None = None
    max_length: int | None = None
    total_digits: int | None = None
    fraction_digits: int | None = None


@dataclass(frozen=True)
class Schema:
    name: str  # root element: GL
    namespace: str
    entities: dict[str, tuple[Field, ...]]  # in the root's order

    @property
    def order(self) -> list[str]:
        return list(self.entities)


def _int(v: str | None) -> int | None:
    return int(v) if v is not None else None


def _field(el: etree._Element) -> Field:
    name = el.get("name")
    if not name or el.get("minOccurs", "1") != "1" or el.get("maxOccurs", "1") != "1":
        raise UnsupportedSchema(f"element {name!r}: only single required elements are supported")
    nillable = el.get("nillable", "false").strip() == "true"
    if t := el.get("type"):
        if t.strip() not in BASES:
            raise UnsupportedSchema(f"element {name}: type {t}")
        return Field(name, t.strip(), nillable)
    r = el.find(f"{XS}simpleType/{XS}restriction")
    if r is None or r.get("base") not in BASES:
        raise UnsupportedSchema(f"element {name}: no supported simple type")
    facets: dict[str, str] = {}
    for c in r:
        if not isinstance(c.tag, str):
            continue
        tag = etree.QName(c).localname
        if tag not in FACETS:
            raise UnsupportedSchema(f"element {name}: facet {tag}")
        facets[tag] = c.get("value", "")
    return Field(
        name,
        r.get("base", ""),
        nillable,
        length=_int(facets.get("length")),
        min_length=_int(facets.get("minLength")),
        max_length=_int(facets.get("maxLength")),
        total_digits=_int(facets.get("totalDigits")),
        fraction_digits=_int(facets.get("fractionDigits")),
    )


def parse_bytes(data: bytes) -> Schema:
    root = etree.fromstring(data, PARSER)
    ns = root.get("targetNamespace", "")
    tops = [e for e in root if isinstance(e.tag, str) and e.tag == f"{XS}element"]
    if not tops:
        raise UnsupportedSchema("no top-level element")
    head = tops[0]
    order = [r.get("ref", "").split(":")[-1] for r in head.iter(f"{XS}element") if r.get("ref")]
    defs: dict[str, tuple[Field, ...]] = {}
    for e in tops[1:]:
        seq = e.find(f"{XS}complexType/{XS}sequence")
        if seq is None:
            raise UnsupportedSchema(f"entity {e.get('name')}: no sequence")
        kids = [c for c in seq if isinstance(c.tag, str)]
        if any(c.tag != f"{XS}element" for c in kids):
            raise UnsupportedSchema(f"entity {e.get('name')}: only element sequences are supported")
        defs[e.get("name", "")] = tuple(_field(c) for c in kids)
    missing = [n for n in order if n not in defs]
    if missing:
        raise UnsupportedSchema(f"root refers to undefined entities {missing}")
    return Schema(head.get("name", ""), ns, {n: defs[n] for n in order})


def parse(path: str | Path) -> Schema:
    return parse_bytes(Path(path).read_bytes())


@functools.cache
def official(name: str) -> Schema:
    """The official XSD named name (GL), from the cache."""
    return parse_bytes(sources.read("xsd", name))


@functools.cache
def official_validator(name: str) -> etree.XMLSchema:
    return etree.XMLSchema(etree.fromstring(sources.read("xsd", name), PARSER))
