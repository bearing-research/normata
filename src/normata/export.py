"""Schemas generated from the Data Package (normata.package): XSD, Arrow/Parquet and JSON Schema 2020-12.

- `xsd_bytes(fmt)`: an XSD in CICPA's shape (root element, entities in order, each a sequence of simple elements with
  their facets and nillable), without CICPA's documentation text. It reads into the same facts as the official XSD,
  and the official examples validate against it (tests).
- `arrow_schema(fmt, entity)`: decimals as decimal128(totalDigits + fractionDigits, fractionDigits) (decimal256 past
  38 digits), dates, times and timestamps in microseconds, each field's element id and Chinese name in its metadata.
- `json_schema(fmt, entity)`: one row as a JSON object, each value the text the XML holds (strings throughout, so
  decimals stay exact), null where the element is nil. A value's pattern is the XSD's lexical space with its facets
  (a decimal's total and fraction digits as XSD counts them, leading and trailing zeros aside); lengths are
  minLength/maxLength. The tests check that it accepts and refuses what the validator does.

Each takes use_errata: the same, from the package with normata's proposed corrections applied (normata.errata).
"""

from __future__ import annotations

from lxml import etree

from normata import package, xsd

XS_NS = "http://www.w3.org/2001/XMLSchema"
JSON_SCHEMA = "https://json-schema.org/draft/2020-12/schema"

# XSD 1.0 lexical spaces (whitespace already collapsed); the same as normata.values checks
_DAY31 = r"(0[1-9]|[12][0-9]|3[01])"
_MONTH_DAY = rf"((0[13578]|1[02])-{_DAY31}|(0[469]|11)-(0[1-9]|[12][0-9]|30)|02-(0[1-9]|1[0-9]|2[0-8]))"  # the Gregorian calendar
_LEAP = r"([0-9]{2}(0[48]|[2468][048]|[13579][26])|([02468][048]|[13579][26])00)"
DATE = (
    rf"-?((?!0000)[0-9]{{4}}-{_MONTH_DAY}|(?!0000){_LEAP}-02-29"
    rf"|[1-9][0-9]{{4,}}-(02-(0[1-9]|[12][0-9])|(0[13-9]|1[0-2])-{_DAY31}))"  # past 9999: as normata.values allows
)
TIME = r"(([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]+)?|24:00:00(\.0+)?)"
ZONE = r"(Z|[+-]((0[0-9]|1[0-3]):[0-5][0-9]|14:00))?"
PATTERNS = {
    "xs:date": f"^{DATE}{ZONE}$",
    "xs:time": f"^{TIME}{ZONE}$",
    "xs:dateTime": f"^{DATE}T{TIME}{ZONE}$",
    "xs:boolean": "^(true|false|1|0)$",
}


def _q(name: str) -> str:
    return f"{{{XS_NS}}}{name}"


def xsd_tree(schema: xsd.Schema) -> etree._Element:
    root = etree.Element(
        _q("schema"),
        nsmap={"xs": XS_NS, schema.name: schema.namespace},
        targetNamespace=schema.namespace,
        elementFormDefault="qualified",
        attributeFormDefault="unqualified",
    )
    head = etree.SubElement(root, _q("element"), name=schema.name)
    seq = etree.SubElement(etree.SubElement(head, _q("complexType")), _q("sequence"))
    for ent in schema.order:
        etree.SubElement(seq, _q("element"), ref=f"{schema.name}:{ent}", minOccurs="0", maxOccurs="unbounded")
    for ent, fields in schema.entities.items():
        e = etree.SubElement(root, _q("element"), name=ent)
        es = etree.SubElement(etree.SubElement(e, _q("complexType")), _q("sequence"))
        for f in fields:
            el = etree.SubElement(es, _q("element"), name=f.name)
            facets = [
                (k, v)
                for k, v in (
                    ("length", f.length),
                    ("minLength", f.min_length),
                    ("maxLength", f.max_length),
                    ("totalDigits", f.total_digits),
                    ("fractionDigits", f.fraction_digits),
                )
                if v is not None
            ]
            if facets:
                el.set("nillable", "true" if f.nillable else "false")
                r = etree.SubElement(etree.SubElement(el, _q("simpleType")), _q("restriction"), base=f.base)
                for k, v in facets:
                    etree.SubElement(r, _q(k), value=str(v))
            else:
                el.set("type", f.base)
                el.set("nillable", "true" if f.nillable else "false")
    return root


def xsd_bytes(fmt: str, use_errata: bool = False) -> bytes:
    """The XSD of a format, from the package."""
    tree = xsd_tree(package.schema(fmt, use_errata))
    etree.indent(tree, space="\t")
    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8") + b"\n"


def arrow_schema(fmt: str, entity: str, use_errata: bool = False):
    """The Arrow schema of an entity's rows (needs normata[parquet])."""
    import pyarrow as pa

    from normata.parquet import arrow_type

    res = package.resource(fmt, entity, use_errata)
    fields = []
    for f in res["schema"]["fields"]:
        meta = {"xsd_type": package.XSD_TYPES[f["type"]]}
        if "cicpa:id" in f:
            meta |= {"element_id": f["cicpa:id"], "zh": f["cicpa:zh"]}
        fields.append(pa.field(f["name"], arrow_type(package.xsd_field(f)), nullable=True, metadata=meta))
    namespace = package.schema(fmt, use_errata).namespace
    return pa.schema(fields, metadata={"format": fmt, "namespace": namespace, "entity": entity})


def decimal_pattern(total: int | None, fraction: int | None) -> str:
    """xs:decimal's lexical space under totalDigits and fractionDigits, counted as XSD counts them: on the value, so
    leading zeros of the integer part and trailing zeros of the fraction do not count."""
    if total is None:
        if fraction is None:
            return r"^[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)$"
        return rf"^[+-]?([0-9]+(\.[0-9]{{0,{fraction}}}0*)?|\.(?=[0-9])[0-9]{{0,{fraction}}}0*)$"
    branches = []
    for k in range(total + 1):  # k significant digits before the point, leaving total - k for the fraction
        m = total - k if fraction is None else min(fraction, total - k)
        whole = "0+" if k == 0 else f"0*[1-9][0-9]{{{k - 1}}}"
        branches.append(rf"{whole}(\.[0-9]{{0,{m}}}0*)?")
    m = total if fraction is None else min(fraction, total)
    branches.append(rf"\.(?=[0-9])[0-9]{{0,{m}}}0*")  # no digit before the point
    return r"^[+-]?(" + "|".join(branches) + r")$"


def _value_schema(f: dict) -> dict:
    x = package.xsd_field(f)
    out: dict
    if x.base == "xs:string":
        out = {"type": "string"}
        c = f.get("constraints", {})
        if "minLength" in c:
            out["minLength"] = c["minLength"]
        if "maxLength" in c:
            out["maxLength"] = c["maxLength"]
    elif x.base == "xs:decimal":
        out = {"type": "string", "pattern": decimal_pattern(x.total_digits, x.fraction_digits)}
    else:
        out = {"type": "string", "pattern": PATTERNS[x.base]}
    if x.nillable:
        out["type"] = ["string", "null"]
    return out


def json_schema(fmt: str, entity: str, use_errata: bool = False) -> dict:
    """A JSON Schema (2020-12) for one row of an entity."""
    res = package.resource(fmt, entity, use_errata)
    props = {}
    for f in res["schema"]["fields"]:
        p = _value_schema(f)
        title = f.get("cicpa:zh")
        if title:
            p = {"title": title, **p}
        if "cicpa:id" in f:
            p["x-cicpa-id"] = f["cicpa:id"]
        props[f["name"]] = p
    return {
        "$schema": JSON_SCHEMA,
        "$id": f"{package.schema(fmt, use_errata).namespace}/{entity}.schema.json",
        "title": f"{fmt} {entity}" + (f" ({res['cicpa:caption']})" if res.get("cicpa:caption") else ""),
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def json_record(
    fmt: str, entity: str, values: dict[str, str | None], use_errata: bool = False
) -> dict[str, str | None]:
    """A row's values (as normata.xmlfile reads them) as the JSON object json_schema describes: whitespace collapsed
    where the XSD type collapses it, as XML Schema does before checking."""
    bases = {f.name: f.base for f in package.schema(fmt, use_errata).entities[entity]}
    return {
        k: v if v is None or bases.get(k, "xs:string") == "xs:string" else v.strip(" \t\n\r") for k, v in values.items()
    }
