"""One entity as the validator sees it: the XSD's fields in order, each joined to the standard text's element, with the
text's keys; and every place where the text and the XSD disagree.

The XSD decides what a file must contain (owner's decision, 17 December 2026): its element names, order, types,
lengths and nillable are the rules whose breach is an error. The text's element for each field is found by English
name within the table (case aside, since one name differs only in case). Where the text is stricter or different, the
validator adds a warning naming both, and `conflicts` lists every such difference once.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Callable
from dataclasses import dataclass

from lxml import etree

from normata import errata, registry, xsd
from normata.registry import Column, Element, Registry
from normata.values import comparable

# The text writes the business-segment levels as one column, Business_Segment_X (010107011, "X" the level); the 2026
# XSDs spell them out as Segment_Reference_Level_N and Business_Segment_Code_N, N = 1 … 10. Those fields are bound to
# the elements they repeat.
SEGMENT_LEVELS = re.compile(r"(Segment_Reference_Level|Business_Segment_Code)_\d+")
SEGMENT_ELEMENTS = {"Segment_Reference_Level": "010101004", "Business_Segment_Code": "010101001"}


@dataclass(frozen=True)
class Source:
    """What a file is checked against: the element list and the XSDs, as published or with normata's errata."""

    name: str  # official or errata
    element_list: Callable[[], Registry]
    schema: Callable[[str], xsd.Schema]
    validator: Callable[[str], etree.XMLSchema]
    table_constraints: Callable[[], dict[tuple[str, str, str], bool]]


OFFICIAL = Source("official", registry.load, xsd.official, xsd.official_validator, dict)
ERRATA = Source("errata", errata.element_list, errata.schema, errata.validator, errata.table_constraints)


def source(use_errata: bool) -> Source:
    return ERRATA if use_errata else OFFICIAL


@dataclass(frozen=True)
class Binding:
    field: xsd.Field
    element: Element | None  # None: the XSD has a field the text's table does not list
    column: Column | None
    required: bool  # 必选 in the text; False for the spelled-out business-segment levels, which a client fills as deep as its structure goes


@dataclass(frozen=True)
class ForeignKey:
    field: str  # this entity's field (XSD name)
    ref_entity: str | None  # the entity referred to (BAS_User), None where the text could not be resolved
    ref_field: str | None  # its field (XSD name)
    ref_text: str
    ref_xsd: str | None = None  # the XSD whose entity is referred to


@dataclass(frozen=True)
class Conflict:
    xsd: str
    entity: str
    field: str | None  # XSD name, None where only the text has the column
    element_id: str | None
    kind: str  # required, type, length, digits, name, undefined
    text: str
    xsd_says: str


@dataclass(frozen=True)
class EntitySpec:
    xsd: str
    entity: str
    caption: str | None
    bindings: tuple[Binding, ...]
    text_only: tuple[Column, ...]  # columns the text lists that the XSD does not have
    primary_key: tuple[str, ...]  # XSD names
    foreign_keys: tuple[ForeignKey, ...]

    @functools.cached_property
    def by_name(self) -> dict[str, Binding]:
        return {b.field.name: b for b in self.bindings}


def _field_name(
    reg: Registry, xsd_name: str, entity: str, element_id: str | None, src: Source = OFFICIAL
) -> str | None:
    """The XSD name of a text element in an entity, if the XSD has it."""
    if element_id is None:
        return None
    el = reg.elements.get(element_id)
    if el is None:
        return None
    schema = src.schema(xsd_name)
    for f in schema.entities.get(entity, ()):
        if f.name.lower() == el.en.lower():
            return f.name
    return None


def _ref_xsd(reg: Registry, entity: str, preferred: str | None) -> str | None:
    """An XSD that defines entity, preferring the one the text names (0108 restates 0101 tables under their names)."""
    found = [x for (x, e) in reg.tables if e == entity]
    if preferred in found:
        return preferred
    return found[0] if found else None


@functools.cache
def entity(xsd_name: str, entity_name: str, src: Source = OFFICIAL) -> EntitySpec:
    return entity_of(src.element_list(), xsd_name, entity_name, src)


def entity_of(reg: Registry, xsd_name: str, entity_name: str, src: Source = OFFICIAL) -> EntitySpec:
    """An entity's spec from a given element list (`normata build` joins a list not yet shipped with the XSDs)."""
    schema = src.schema(xsd_name)
    own = src.table_constraints()
    fields = schema.entities[entity_name]
    table = reg.table(xsd_name, entity_name)
    cols = table.columns if table else ()
    by_en: dict[str, tuple[Element, Column]] = {}
    for c in cols:
        el = reg.elements.get(c.element_id)
        if el is not None:
            by_en.setdefault(el.en.lower(), (el, c))
    bindings = []
    used = set()
    segment_x = by_en.get("business_segment_x")
    for f in fields:
        hit = by_en.get(f.name.lower())
        required = hit[0].required if hit else False
        if hit is None and segment_x is not None and (m := SEGMENT_LEVELS.fullmatch(f.name)):
            hit = (reg.elements[SEGMENT_ELEMENTS[m[1]]], segment_x[1])
        if hit:
            used.add(hit[1].position)
            required = own.get((xsd_name, entity_name, hit[0].id), required)
        bindings.append(Binding(f, hit[0] if hit else None, hit[1] if hit else None, required))
    text_only = tuple(c for c in cols if c.position not in used)
    names: dict[int, str] = {}
    for b in bindings:
        if b.column is not None:
            names.setdefault(b.column.position, b.field.name)
    pk = tuple(names[c.position] for c in cols if c.primary_key and c.position in names)
    fks = []
    for c in cols:
        if not c.foreign_key or c.position not in names:
            continue
        ref_field = rx = None
        if c.ref_entity and c.ref_element_id:
            rx = _ref_xsd(reg, c.ref_entity, c.ref_xsd)
            ref_field = _field_name(reg, rx, c.ref_entity, c.ref_element_id, src) if rx else None
        fks.append(
            ForeignKey(
                names[c.position], c.ref_entity if ref_field else None, ref_field, c.ref_text, rx if ref_field else None
            )
        )
    return EntitySpec(
        xsd_name, entity_name, table.caption if table else None, tuple(bindings), text_only, pk, tuple(fks)
    )


def _xsd_type(f: xsd.Field) -> str:
    facets = [
        f"{k} {v}"
        for k, v in (
            ("length", f.length),
            ("maxLength", f.max_length),
            ("totalDigits", f.total_digits),
            ("fractionDigits", f.fraction_digits),
        )
        if v is not None
    ]
    return f.base + (f" ({', '.join(facets)})" if facets else "")


def conflicts(xsd_name: str, src: Source = OFFICIAL) -> list[Conflict]:
    """Every difference between the standard text and the XSD for one file format."""
    return [c for ent in src.schema(xsd_name).order for c in conflicts_of(xsd_name, ent, src)]


@functools.cache
def conflicts_of(xsd_name: str, ent: str, src: Source = OFFICIAL) -> tuple[Conflict, ...]:
    """Every difference between the standard text and the XSD for one entity."""
    out: list[Conflict] = []
    reg = src.element_list()
    sp = entity(xsd_name, ent, src)
    for b in sp.bindings:
        f, el = b.field, b.element
        if el is None:
            out.append(Conflict(xsd_name, ent, f.name, None, "name", "not in the table", f.name))
            continue
        if el.en != f.name and not SEGMENT_LEVELS.fullmatch(f.name):
            out.append(Conflict(xsd_name, ent, f.name, el.id, "name", el.en, f.name))
        if b.required == f.nillable and not SEGMENT_LEVELS.fullmatch(f.name):
            out.append(
                Conflict(
                    xsd_name, ent, f.name, el.id, "required", el.constraint_text, f"nillable={str(f.nillable).lower()}"
                )
            )
        r = el.representation
        text = f"{el.type} {el.repr}"
        if not comparable(r, f):
            out.append(Conflict(xsd_name, ent, f.name, el.id, "type", text, _xsd_type(f)))
        elif r.kind == "string" and (r.length, r.max_length) != (f.length, f.max_length):
            out.append(Conflict(xsd_name, ent, f.name, el.id, "length", text, _xsd_type(f)))
        elif r.kind in ("decimal", "integer") and (r.total_digits, r.fraction_digits) != (
            f.total_digits,
            f.fraction_digits if f.fraction_digits is not None else 0 if r.kind == "integer" else None,
        ):
            out.append(Conflict(xsd_name, ent, f.name, el.id, "digits", text, _xsd_type(f)))
    for c in sp.text_only:
        el = reg.elements.get(c.element_id)
        if el is None:
            out.append(Conflict(xsd_name, ent, None, c.element_id, "undefined", "id not defined", "—"))
        else:
            out.append(Conflict(xsd_name, ent, None, el.id, "name", el.en, "not in the XSD"))
    return tuple(out)
