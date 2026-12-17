"""The element list as a Frictionless Data Package (v2): normata's canonical description of the CICPA formats.

`data/datapackage.json` has one tabular resource per entity of each format (named `gl.gl_details`, its rows in
`GL/GL_Details.parquet` as `normata to-parquet` writes them). Each resource's Table Schema lists the XSD's elements
in the XSD's order:

- `type` (string, number, boolean, date, time, datetime) and `constraints` (`required` for an element that may not
  be nil; `minLength`, `maxLength`) as Table Schema has them; `missingValues` is empty, since an empty string is a
  value in these formats and only nil is missing;
- what Table Schema cannot say, with an `xsd:` prefix: `xsd:length` (an exact length, also given as minLength and
  maxLength), `xsd:totalDigits` and `xsd:fractionDigits` (Table Schema numbers have no precision). These are the
  XSD's; the standard's text writes its own as `cicpa:repr` (N..20,4), which disagrees with the XSD in places
  (`normata conflicts`), so the XSD's digits are kept apart rather than read from repr;
- the standard text's element the field carries, with a `cicpa:` prefix: `cicpa:id` (nine digits), `cicpa:zh`,
  `cicpa:en` (the text's English name, where the XSD spells it otherwise), `cicpa:type` (字符型 …), `cicpa:repr`,
  `cicpa:constraint` (必选/可选), `cicpa:source`, `cicpa:standard` and `cicpa:position` (its place in the text's
  table);
- `primaryKey` and `foreignKeys` from the text's key tables, where both ends are elements of the XSDs.

Each resource also keeps the text's own table (`cicpa:standard`, `cicpa:caption`, and `cicpa:columns`: each column's
position, element and key, including columns the XSD does not have and references that could not be resolved, with
the text's wording in `refText`). The package's `cicpa:formats` gives each format's namespace, and `cicpa:elements`
every element definition once: the field copies are for readers, the registry reads the definitions. No 说明 prose
is kept.

From this package normata.export writes the XSDs (equivalent to CICPA's: the tests compare them), Arrow and Parquet
schemas and JSON Schemas for single records. `normata build` writes the package from the standards' PDFs and the
official XSDs.
"""

from __future__ import annotations

import functools
import json

from normata import registry, sources, spec, xsd
from normata.registry import Registry

PROFILE = "https://datapackage.org/profiles/2.0/datapackage.json"
TS_TYPES = {
    "xs:string": "string",
    "xs:decimal": "number",
    "xs:boolean": "boolean",
    "xs:date": "date",
    "xs:time": "time",
    "xs:dateTime": "datetime",
}
XSD_TYPES = {v: k for k, v in TS_TYPES.items()}
ELEMENT_KEYS = ("id", "zh", "en", "type", "repr", "constraint", "source", "standard")


class PackageError(ValueError):
    """The package does not describe what was asked, or is not one normata can read."""


def resource_name(fmt: str, entity: str) -> str:
    return f"{fmt}.{entity}".lower()


def _element(e: registry.Element) -> dict:
    return {
        "id": e.id,
        "zh": e.zh,
        "en": e.en,
        "type": e.type,
        "repr": e.repr,
        "constraint": e.constraint_text,
        "source": e.source,
        "standard": e.standard,
    }


def _field(b: spec.Binding) -> dict:
    f = b.field
    out: dict = {"name": f.name, "type": TS_TYPES[f.base]}
    c: dict = {"required": not f.nillable}
    if f.length is not None:
        out["xsd:length"] = f.length
        c["minLength"] = c["maxLength"] = f.length
    if f.min_length is not None:
        c["minLength"] = f.min_length
    if f.max_length is not None:
        c["maxLength"] = f.max_length
    if f.base == "xs:boolean":
        out |= {"trueValues": ["true", "1"], "falseValues": ["false", "0"]}
    if f.total_digits is not None:
        out["xsd:totalDigits"] = f.total_digits
    if f.fraction_digits is not None:
        out["xsd:fractionDigits"] = f.fraction_digits
    out["constraints"] = c
    if b.element is not None:
        el = _element(b.element)
        out |= {f"cicpa:{k}": v for k, v in el.items() if k != "en" or v != f.name}
    if b.column is not None:
        out["cicpa:position"] = b.column.position
    return out


def _column(c: registry.Column) -> dict:
    out: dict = {"position": c.position, "id": c.element_id}
    if c.primary_key:
        out["primaryKey"] = True
    if c.foreign_key:
        out["foreignKey"] = True
    if c.ref_entity:
        out["ref"] = {"format": c.ref_xsd, "entity": c.ref_entity, "id": c.ref_element_id}
    if c.ref_text:
        out["refText"] = c.ref_text
    return out


def make(reg: Registry, src: spec.Source = spec.OFFICIAL) -> dict:
    """The package descriptor for an element list, joined with the XSDs (official ones must be in the cache)."""
    formats, resources = [], []
    for fmt in sources.names("xsd"):
        schema = src.schema(fmt)
        formats.append({"name": fmt, "namespace": schema.namespace, "standards": reg.standards_of(fmt)})
        for ent in schema.order:
            sp = spec.entity_of(reg, fmt, ent, src)
            ts: dict = {"fields": [_field(b) for b in sp.bindings], "missingValues": []}
            if sp.primary_key:
                ts["primaryKey"] = list(sp.primary_key)
            fks = [
                {
                    "fields": [k.field],
                    "reference": {"resource": resource_name(k.ref_xsd, k.ref_entity), "fields": [k.ref_field]},
                }
                for k in sp.foreign_keys
                if k.ref_xsd and k.ref_entity and k.ref_field
            ]
            if fks:
                ts["foreignKeys"] = fks
            res: dict = {
                "name": resource_name(fmt, ent),
                "type": "table",
                "path": f"{fmt}/{ent}.parquet",
                "format": "parquet",
                "mediatype": "application/vnd.apache.parquet",
                "schema": ts,
                "cicpa:format": fmt,
                "cicpa:entity": ent,
            }
            if (table := reg.table(fmt, ent)) is not None:
                res |= {
                    "cicpa:standard": table.standard,
                    "cicpa:caption": table.caption,
                    "cicpa:columns": [_column(c) for c in table.columns],
                }
            resources.append(res)
    out = {
        "$schema": PROFILE,
        "name": "cicpa-audit-data",
        "title": "CICPA audit data standards T/CICPA 0101-0114: element list",
        "description": (
            "Element identifiers, names, types, representations, constraints and keys of the CICPA audit data "
            "standards, joined with the official XSDs. Made by normata, which is not affiliated with CICPA; the "
            "standards' text is not included."
        ),
        "cicpa:formats": formats,
        "cicpa:elements": [_element(e) for _, e in sorted(reg.elements.items())],
        "resources": resources,
    }
    if src is not spec.OFFICIAL:
        out["name"] += "-errata"
        out["description"] += (
            " With normata's proposed corrections (errata) applied: these are not CICPA's and have not been reviewed "
            "by CICPA."
        )
    return out


def dumps(descriptor: dict) -> str:
    return json.dumps(descriptor, ensure_ascii=False, indent=1) + "\n"


# -- reading the shipped package ------------------------------------------------------------------------------------


@functools.cache
def descriptor(use_errata: bool = False) -> dict:
    """The shipped package, or (use_errata) the package made from the element list and XSDs with normata's errata
    applied, which needs the official XSDs in the cache."""
    if not use_errata:
        return registry.descriptor()
    return make(spec.ERRATA.element_list(), spec.ERRATA)


def formats(d: dict | None = None) -> list[str]:
    return [f["name"] for f in (d or registry.descriptor())["cicpa:formats"]]


def resources_of(fmt: str, d: dict | None = None) -> list[dict]:
    d = d or registry.descriptor()
    out = [r for r in d["resources"] if r["cicpa:format"] == fmt]
    if not out:
        raise PackageError(f"no format {fmt!r} in the package")
    return out


def xsd_field(f: dict) -> xsd.Field:
    """A Table Schema field as the XSD element it describes."""
    c = f.get("constraints", {})
    exact = f.get("xsd:length")
    return xsd.Field(
        name=f["name"],
        base=XSD_TYPES[f["type"]],
        nillable=not c.get("required", False),
        length=exact,
        min_length=None if exact is not None else c.get("minLength"),
        max_length=None if exact is not None else c.get("maxLength"),
        total_digits=f.get("xsd:totalDigits"),
        fraction_digits=f.get("xsd:fractionDigits"),
    )


def _schema(fmt: str, d: dict) -> xsd.Schema:
    info = next((f for f in d["cicpa:formats"] if f["name"] == fmt), None)
    if info is None:
        raise PackageError(f"no format {fmt!r} in the package")
    ents = {r["cicpa:entity"]: tuple(xsd_field(f) for f in r["schema"]["fields"]) for r in resources_of(fmt, d)}
    return xsd.Schema(fmt, info["namespace"], ents)


@functools.cache
def schema(fmt: str, use_errata: bool = False) -> xsd.Schema:
    """A format as the package describes it, in the shape normata reads official XSDs into."""
    return _schema(fmt, descriptor(use_errata))


def resource(fmt: str, entity: str, use_errata: bool = False) -> dict:
    for r in resources_of(fmt, descriptor(use_errata)):
        if r["cicpa:entity"] == entity:
            return r
    raise PackageError(f"{fmt} has no entity {entity!r}")
